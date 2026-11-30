"""FreightAudit AI — HTTP API.

The audited rules live in `audit.py`; document reading lives in `ingest.py`.
This module owns only transport concerns: request shapes, auth, persistence,
and mapping domain errors onto status codes.

The one place worth reading carefully is `preview_upload`. Its job is to turn
an uploaded file into rows a human can approve, and to *never* answer with
rows whose numbers are placeholders. When that is impossible it returns the
reason, with hints, and the UI shows it.
"""
import io
import os
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from pydantic import BaseModel, EmailStr
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from . import contracts, models as m
from .audit import audit_invoice, cents, unchecked_rules
from .db import Base, SessionLocal, engine, ensure_columns
from .fields import carrier_key, round_money
from .ingest import MAX_BYTES, parse_upload
from .ingest_errors import IngestIssue
from .notes import normalised
from .reconcile import build_bridge

Base.metadata.create_all(bind=engine)
ensure_columns()
app = FastAPI(title="FreightAudit AI", version="0.2.0")
DEFAULT_ORIGINS = "http://localhost:3000,http://127.0.0.1:3000"
origins = [o.strip() for o in os.getenv("CORS_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=os.getenv("CORS_ORIGIN_REGEX", r"https://.*\.(e2b\.app|vercel\.app)"),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
passwords = PasswordHash.recommended()
SECRET = os.getenv("JWT_SECRET")


def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def token_for(user: m.User) -> str:
    if not SECRET:
        raise HTTPException(503, "JWT_SECRET is not configured")
    exp = datetime.now(timezone.utc) + timedelta(hours=12)
    return jwt.encode({"sub": str(user.id), "exp": exp}, SECRET, algorithm="HS256")


def actor(authorization: str | None = Header(default=None), session: Session = Depends(db)) -> m.User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Sign in required")
    try:
        payload = jwt.decode(authorization[7:], SECRET, algorithms=["HS256"])
        user = session.get(m.User, int(payload["sub"]))
    except Exception:
        user = None
    if not user:
        raise HTTPException(401, "Session expired or invalid")
    return user


class Credentials(BaseModel):
    email: EmailStr
    password: str


class ContractCreate(BaseModel):
    carrier: str
    source_name: str = "Manual terms"
    fuel_percent: float | None = None
    fuel_per_mile: float | None = None
    flat_fee: float | None = None


class Approve(BaseModel):
    fuel_percent: float | None = None
    fuel_per_mile: float | None = None
    flat_fee: float | None = None
    effective_date: str | None = None


class Review(BaseModel):
    status: str


class ClaimRequest(BaseModel):
    body: str | None = None


class AuditRequest(BaseModel):
    file_name: str
    rows: list[dict]


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/auth/register")
def register(data: Credentials, s: Session = Depends(db)):
    if len(data.password) < 12:
        raise HTTPException(422, "Password must be at least 12 characters")
    if s.query(m.User).count():
        raise HTTPException(403, "Workspace is already initialized; ask its administrator to create users.")
    user = m.User(email=data.email.lower(), password_hash=passwords.hash(data.password))
    s.add(user)
    s.commit()
    s.refresh(user)
    return {"access_token": token_for(user), "token_type": "bearer", "email": user.email}


@app.post("/auth/login")
def login(data: Credentials, s: Session = Depends(db)):
    user = s.query(m.User).filter_by(email=data.email.lower()).first()
    if not user or not passwords.verify(data.password, user.password_hash):
        raise HTTPException(401, "Email or password incorrect")
    return {"access_token": token_for(user), "token_type": "bearer", "email": user.email}


@app.get("/auth/me")
def me(user: m.User = Depends(actor)):
    return {"email": user.email}


@app.post("/contracts")
def create_contract(data: ContractCreate, s: Session = Depends(db), user: m.User = Depends(actor)):
    terms = {
        key: value
        for key, value in (
            ("fuel_percent", data.fuel_percent),
            ("fuel_per_mile", data.fuel_per_mile),
            ("flat_fee", data.flat_fee),
        )
        if value is not None
    }
    contract = m.Contract(carrier=data.carrier.strip(), source_name=data.source_name, status="draft", terms=terms)
    s.add(contract)
    s.commit()
    s.refresh(contract)
    return contract_out(contract)


@app.post("/contracts/propose")
async def propose_contract(
    carrier: str = Form(...),
    file: UploadFile = File(...),
    s: Session = Depends(db),
    user: m.User = Depends(actor),
):
    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Maximum file size is 25 MB")
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(415, "Upload a text-based PDF rate sheet")
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(raw))
        pages: list[tuple[int, str]] = []
        for index, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if not text.strip():
                raise HTTPException(422, f"Page {index} has no selectable text. Scanned PDFs are not supported.")
            pages.append((index, text))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, f"Could not read rate sheet: {exc}")

    terms = contracts.propose_terms(pages, carrier.strip())
    contract = m.Contract(
        carrier=carrier.strip(),
        source_name=file.filename or "Uploaded rate sheet",
        status="draft",
        terms=terms,
    )
    s.add(contract)
    s.commit()
    s.refresh(contract)
    return contract_out(contract)


def _propose_terms(pages: list[tuple[int, str]], carrier: str) -> dict:
    """Propose fuel terms from a rate sheet.

    Kept as a thin alias so callers inside this module keep one obvious way in;
    the implementation lives in `contracts.py`.
    """
    return contracts.propose_terms(pages, carrier)


@app.get("/contracts")
def list_contracts(s: Session = Depends(db), user: m.User = Depends(actor)):
    return [contract_out(c) for c in s.query(m.Contract).order_by(m.Contract.id.desc()).all()]


def contract_out(c: m.Contract) -> dict:
    return {"id": c.id, "carrier": c.carrier, "status": c.status, "terms": c.terms, "source_name": c.source_name}


@app.post("/contracts/{cid}/approve")
def approve(cid: int, data: Approve, s: Session = Depends(db), user: m.User = Depends(actor)):
    contract = s.get(m.Contract, cid)
    if not contract:
        raise HTTPException(404, "Contract not found")
    for key in ("fuel_percent", "fuel_per_mile", "flat_fee"):
        value = getattr(data, key)
        if value is not None:
            contract.terms = {**contract.terms, key: value}
    if data.effective_date:
        contract.terms = {**contract.terms, "effective_date": data.effective_date}
    contract.status = "approved"
    s.commit()
    return contract_out(contract)


@app.post("/uploads/preview")
async def preview_upload(file: UploadFile = File(...), user: m.User = Depends(actor)):
    """Read an upload into reviewable rows, or explain why that is impossible.

    Deliberately no silent-empty response: the only way to receive `rows` is for
    every row to carry a positive billed total, a real reference, and a carrier.
    """
    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Maximum file size is 25 MB")
    try:
        result = parse_upload(file.filename or "upload", raw)
    except IngestIssue as issue:
        raise HTTPException(issue.status, issue.as_dict())

    if result.blocking_issues and not result.invoices:
        first = result.blocking_issues[0]
        raise HTTPException(first.status, result.as_dict())
    return result.as_dict()


@app.post("/audits")
def run_audit(req: AuditRequest, s: Session = Depends(db), user: m.User = Depends(actor)):
    if not req.rows or len(req.rows) > 5000:
        raise HTTPException(422, "Provide between 1 and 5,000 previewed rows")
    required = {"reference", "carrier", "billed_total", "fingerprint"}
    for index, row in enumerate(req.rows, start=1):
        if not required <= row.keys():
            raise HTTPException(422, f"Row {index} is missing a required field")
        if not isinstance(row.get("billed_total"), (int, float)) or row["billed_total"] <= 0:
            raise HTTPException(422, f"Row {index} has no positive billed total; re-run the preview")

    # One lookup table for approved terms, keyed by normalised carrier name.
    # Exact matching here used to skip the fuel rule whenever an invoice wrote
    # the carrier differently from the contract, which reads as "no findings".
    approved: dict[str, m.Contract] = {}
    for contract in s.query(m.Contract).filter_by(status="approved").order_by(m.Contract.id).all():
        approved[carrier_key(contract.carrier)] = contract  # newest wins

    results = []
    for row in req.rows:
        invoice = m.Invoice(
            reference=str(row["reference"]).strip()[:120],
            carrier=str(row["carrier"]).strip()[:200],
            invoice_date=str(row.get("invoice_date") or "")[:20],
            # The total is rounded the way a spreadsheet rounds it, so a total
            # that arrives from the browser cannot reintroduce banker's
            # rounding on its way into the database.
            billed_total=round_money(row["billed_total"]),
            linehaul=float(row.get("linehaul") or 0),
            fuel_amount=float(row.get("fuel_amount") or 0),
            fuel_percent=float(row.get("fuel_percent") or 0),
            lane=str(row.get("lane") or "")[:200],
            miles=float(row.get("miles") or 0),
            file_name=req.file_name,
            source_page=_page_number(row.get("source_page")),
            fingerprint=str(row["fingerprint"]),
            # Carry the preview's own notes forward: an invoice whose fuel
            # surcharge could not be checked must not look like a clean audit.
            # The kind is kept, because "confirm the party being billed" is
            # still an open question once the preview is gone.
            notes=normalised(row.get("warnings"))[:10],
            # The reconciliation bridge is evidence, so it is stored with the
            # invoice rather than recomputed and possibly forgotten. It is
            # rebuilt here from the document's own components, so a bridge
            # edited in the browser cannot become the stored truth.
            bridge=_clean_bridge(
                row.get("bridge"),
                _rebuild_bridge(row),
                float(row["billed_total"]),
            ),
        )
        prior = {
            inv.fingerprint
            for inv in s.query(m.Invoice)
            .filter_by(carrier=invoice.carrier, reference=invoice.reference)
            .all()
        }
        s.add(invoice)
        s.flush()
        contract = approved.get(carrier_key(invoice.carrier))
        contract_data = (
            {"id": contract.id, "source_name": contract.source_name, "terms": contract.terms}
            if contract
            else {"terms": {}}
        )
        audit_input = {**row, "file_name": req.file_name, "miles": invoice.miles}
        findings = audit_invoice(audit_input, contract_data, prior)
        unchecked = unchecked_rules(audit_input, contract_data)
        if unchecked:
            # A JSON column is not change-tracked: assign a new list, or the
            # note is silently lost and the invoice looks cleanly checked.
            invoice.notes = [*(invoice.notes or []), *unchecked]
        for finding in findings:
            obj = m.Finding(
                invoice_id=invoice.id,
                rule=finding["rule"],
                variance=finding["variance"],
                billed=finding["billed"],
                expected=finding["expected"],
                explanation=finding["explanation"],
                evidence=finding["evidence"],
            )
            s.add(obj)
            s.flush()
            results.append(finding_out(obj, invoice))
    s.commit()
    return {
        "invoice_count": len(req.rows),
        "finding_count": len(results),
        "potential_variance": cents(sum(x["variance"] for x in results)),
        "findings": results,
    }


@app.get("/audits")
def list_audits(s: Session = Depends(db), user: m.User = Depends(actor)):
    invoices = s.query(m.Invoice).order_by(m.Invoice.id.desc()).limit(300).all()
    out = []
    for invoice in invoices:
        findings = s.query(m.Finding).filter_by(invoice_id=invoice.id).all()
        out.append(
            {
                "id": invoice.id,
                "reference": invoice.reference,
                "carrier": invoice.carrier,
                "invoice_date": invoice.invoice_date,
                "billed_total": invoice.billed_total,
                "file_name": invoice.file_name,
                # Notes keep their kind: a "confirm this" ask stays an ask
                # once the preview is gone and the invoice sits in the queue.
                "notes": normalised(invoice.notes or []),
                "bridge": invoice.bridge or {},
                "findings": [finding_out(f, invoice) for f in findings],
            }
        )
    return out


def _page_number(value) -> int:
    """Accept 1, "1", 1.0, or nothing; never raise on a preview payload."""
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return 1
    return number if number > 0 else 1


def _rebuild_bridge(row: dict) -> dict:
    """Rebuild the bridge from the components the reader found.

    The row carries the components it read out of the document -- the item
    sum, the subtotal, the discount and tax rates, and the cell each came
    from. Rebuilding here means the stored bridge is derived from the
    document rather than from whatever the browser sent back.
    """
    components = row.get("components") or {}
    if not isinstance(components, dict):
        return {}
    try:
        total = float(row.get("billed_total"))
    except (TypeError, ValueError):
        return {}
    return build_bridge(
        items_total=components.get("item_total"),
        subtotal=components.get("subtotal"),
        discount_rate=components.get("discount_rate"),
        tax_rate=components.get("tax_rate"),
        total=total,
        linehaul=components.get("linehaul"),
        tax_label=components.get("tax_label") or "Tax",
        evidence=components.get("evidence") or {},
    ) or {}


def _clean_bridge(value, rebuilt: dict | None = None, billed_total: float | None = None) -> dict:
    """Keep only the shape of a bridge the app itself produced.

    The bridge arrives from the browser, so it is untrusted input. When the
    row carries the components the reader found, the bridge is rebuilt from
    those instead. Nothing here can invent an amount: a line without a real
    number is dropped rather than defaulted to zero, and the total of the
    stored bridge is the invoice's own billed total, so the two cannot drift
    apart.
    """
    source = rebuilt if rebuilt else value
    if not isinstance(source, dict):
        return {}
    lines = []
    for line in source.get("lines") or []:
        if not isinstance(line, dict):
            continue
        try:
            amount = float(line.get("amount"))
        except (TypeError, ValueError):
            continue
        label = str(line.get("label") or "").strip()[:120]
        if not label:
            continue
        lines.append(
            {
                "label": label,
                "amount": round_money(amount),
                "kind": str(line.get("kind") or "other")[:40],
                "source": str(line.get("source") or "")[:120],
            }
        )
    try:
        total = float(source.get("total"))
    except (TypeError, ValueError):
        total = None
    if billed_total is not None:
        # The bridge has to describe the total that was actually billed.
        total = round_money(billed_total)
    return {
        "lines": lines,
        "total": round_money(total) if total is not None else None,
        "reconciles": bool(source.get("reconciles")),
        "notes": [str(note)[:300] for note in (source.get("notes") or [])][:10],
    }


def finding_out(f: m.Finding, invoice: m.Invoice) -> dict:
    return {
        "id": f.id,
        "invoice_id": invoice.id,
        "reference": invoice.reference,
        "carrier": invoice.carrier,
        "invoice_date": invoice.invoice_date,
        "rule": f.rule,
        "variance": f.variance,
        "billed": f.billed,
        "expected": f.expected,
        "explanation": f.explanation,
        "evidence": f.evidence,
        "status": f.status,
    }


@app.patch("/findings/{fid}")
def review(fid: int, data: Review, s: Session = Depends(db), user: m.User = Depends(actor)):
    if data.status not in ("open", "accepted", "dismissed"):
        raise HTTPException(422, "Invalid decision")
    finding = s.get(m.Finding, fid)
    if not finding:
        raise HTTPException(404, "Finding not found")
    finding.status = data.status
    s.commit()
    return {"id": finding.id, "status": finding.status}


@app.post("/findings/{fid}/claim.pdf")
def claim_pdf(fid: int, request: ClaimRequest, s: Session = Depends(db), user: m.User = Depends(actor)):
    finding = s.get(m.Finding, fid)
    if not finding:
        raise HTTPException(404, "Finding not found")
    invoice = s.get(m.Invoice, finding.invoice_id)
    default_body = (
        f"Subject: Dispute of invoice {invoice.reference}\n\n"
        f"Dear {invoice.carrier},\n\n"
        f"We are requesting a review of invoice {invoice.reference}, dated {invoice.invoice_date}. "
        f"Our review identified a potential {finding.rule} variance of ${finding.variance:,.2f}.\n\n"
        f"Billed amount reviewed: ${finding.billed:,.2f}\n"
        f"Expected amount under reviewed terms: ${finding.expected:,.2f}\n\n"
        f"Basis: {finding.explanation}\n\n"
        f"Evidence reference: {finding.evidence}\n\n"
        "Please review and provide a corrected invoice or supporting documentation. "
        "This draft is subject to our review and is not yet sent.\n\n"
        "Regards,\nFreight Accounts Payable"
    )
    body = (request.body or default_body).strip()
    if not body or len(body) > 20000:
        raise HTTPException(422, "Draft must contain 1 to 20,000 characters")
    if any(ord(ch) > 255 for ch in body):
        body = body.encode("latin-1", "replace").decode("latin-1")
    claim = m.Claim(finding_id=finding.id, body=body)
    s.add(claim)
    s.commit()
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Freight invoice dispute draft", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=11)
    for para in body.split("\n"):
        pdf.multi_cell(0, 7, para or " ", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    data = bytes(pdf.output())
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="dispute-{invoice.reference}.pdf"'},
    )
