"""The vocabulary of a note attached to a previewed invoice.

A preview tells the reviewer three different kinds of thing, and showing them
all the same way is what made the invoice preview look like an error report
rather than a reading of a document:

* **confirm** -- a person has to decide something before the row can be
  trusted. "The carrier was identified from the document; confirm it is the
  party being billed." This is the only kind that asks for an action.
* **unverifiable** -- something could not be checked from the document. "This
  invoice states no fuel surcharge." Nothing is wrong with the file; it is
  the limit of what the file supports.
* **note** -- a neutral fact about how the document was read. "The invoice
  does not name a linehaul; it is the sum of the freight line items."

The distinction is not cosmetic. A derived linehaul and an unverified fuel
figure used to look identical, so a reviewer could not tell which of them
were worth their attention.

Both the local readers and the AI adapter write notes in this shape, and the
API stores their text, so a note survives a round trip without carrying a
kind that only mattered to the reader that produced it.
"""
from __future__ import annotations

# A person has to confirm something.
CONFIRM = "confirm"
# Something could not be checked from the document.
UNVERIFIABLE = "unverifiable"
# A neutral fact about how the document was read.
NOTE = "note"

KINDS = (CONFIRM, UNVERIFIABLE, NOTE)


def note(text: str, kind: str = NOTE) -> dict[str, str]:
    """One note, with the kind that says what it asks of the reviewer."""
    return {"text": str(text), "kind": kind if kind in KINDS else NOTE}


def normalise(value) -> dict[str, str]:
    """A note in this shape, whatever it arrived as.

    Notes reach the API from three places -- the local readers, the AI
    adapter, and a browser that may be running an older build -- so a plain
    string is accepted and treated as a neutral note.
    """
    if isinstance(value, dict):
        text = str(value.get("text") or "").strip()
        kind = str(value.get("kind") or NOTE)
        if not text:
            return {"text": "", "kind": NOTE}
        return {"text": text, "kind": kind if kind in KINDS else NOTE}
    text = str(value or "").strip()
    return {"text": text, "kind": NOTE}


def normalised(notes: list) -> list[dict[str, str]]:
    """Every note in this shape, in order, with the empty ones dropped."""
    return [n for n in (normalise(x) for x in notes or []) if n["text"]]


def texts(notes: list) -> list[str]:
    """Just the words, for storing and for plain-text assertions."""
    return [n["text"] for n in normalised(notes)]
