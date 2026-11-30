'use client';
// The upload preview: what was read, what it adds up to, and what could not
// be verified.
//
// This is a module with a small interface on purpose. The preview used to be
// a single expression buried in a 3,000-character line of `page.tsx`, which
// made it impossible to render on its own and therefore impossible to check.
// Everything a reviewer sees after choosing a file is rendered here, so the
// same code path can be rendered in a test and compared against what the
// server sent.

export type BridgeLine={label:string;amount:number;kind:string;source?:string};
export type Bridge={lines:BridgeLine[];total:number;reconciles:boolean;notes?:string[]};

// A note attached to a row or to the file. `kind` says what the note asks of
// the reviewer: "confirm" needs an answer, "unverifiable" is a limit on what
// could be checked, "note" is a neutral fact about how the file was read.
export type Note={text:string;kind:string};

export function noteKind(value:unknown):Note{
  if(value&&typeof value==='object'&&!Array.isArray(value)){
    const v=value as {text?:unknown;kind?:unknown};
    const text=typeof v.text==='string'?v.text:'';
    const kind=typeof v.kind==='string'?v.kind:'note';
    return {text,kind};
  }
  return {text:typeof value==='string'?value:'',kind:'note'};
}

export type ReviewRow={
  reference:string;
  carrier:string;
  invoice_date?:string;
  billed_total:number;
  linehaul:number;
  fuel_amount:number;
  fuel_percent:number;
  lane?:string;
  miles?:number;
  source_page?:number;
  warnings?:Note[]|string[];
  bridge?:Bridge;
  fuel_stated?:boolean;
  linehaul_derived?:boolean;
};

export type PreviewIssue={code:string;message:string;field?:string|null;row?:number|null;blocking:boolean;scope?:string;hints?:string[]};

export type PreviewPayload={
  file_name:string;
  engine:string;
  count:number;
  rows:ReviewRow[];
  issues:PreviewIssue[];
  warnings:Note[]|string[];
  notes:string[];
  partial?:boolean;
  truncated?:boolean;
  notice:string;
  ai_error?:string|null;
};

export const ENGINE_LABEL:Record<string,string>={
  'table':'Header row + invoice rows',
  'document':'Invoice template layout',
  'pdf':'PDF text',
  'ai-document':'AI read (validated)',
  'ai-columns':'AI column mapping',
  'none':'No reader matched',
};

// What each kind of note is asking of the reviewer.
export const NOTE_LABEL:Record<string,string>={
  'confirm':'Confirm',
  'unverifiable':'Not verified',
  'note':'Note',
};

export const fmt=(v:number)=>new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(v);
// A carrier may publish its fuel surcharge as a table of index bands rather
// than as one rate. The table is what gets approved, so the label has to say
// so: a reviewer reading "27%" would think a single rate was approved.
export type FuelBand={low:number;high:number;rates:number[]};
export function bandRates(terms:Record<string,any>):number[]{
  const bands=(terms?.fuel_percent_bands||[]) as FuelBand[];
  const rates:number[]=[];
  for(const band of bands)for(const rate of band.rates||[])rates.push(Number(rate));
  return rates.filter((rate)=>Number.isFinite(rate)).sort((a,b)=>a-b);
}
export function fuelRateLabel(terms:Record<string,any>):string{
  if(!terms)return '—';
  if(terms.fuel_percent!=null)return `${terms.fuel_percent}%`;
  if(terms.fuel_per_mile!=null)return `$${terms.fuel_per_mile}/mi`;
  if(terms.flat_fee!=null)return `$${terms.flat_fee} flat`;
  const rates=bandRates(terms);
  if(rates.length)return `${rates.length} rates · ${rates[0]}%–${rates[rates.length-1]}%`;
  return '—';
}
// The bridge shows a discount as a negative amount, so it reads as a
// subtraction: "$2,025.00 − $101.25 = $1,923.75".
export const signed=(v:number)=>v<0?`− ${fmt(Math.abs(v))}`:fmt(v);

// A row that states no fuel figure is not the same as a row that states a
// fuel figure of zero. The first cannot be checked; the second can.
export function fuelText(row:ReviewRow):string{
  if(row.fuel_stated===false)return 'not stated';
  if(row.fuel_amount)return `${fmt(row.fuel_amount)}${row.fuel_percent?` (${row.fuel_percent}%)`:''}`;
  if(row.fuel_percent)return `${row.fuel_percent}%`;
  if(row.fuel_stated===true)return fmt(0);
  return 'not stated';
}

// The reconciliation bridge: the arithmetic behind a billed total, with the
// cell each component was read from.
export function BridgeView({bridge}:{bridge:Bridge}){
  return <div className="bridge">
    <div className="bridgehead"><b>How this total is made up</b><span className={`badge ${bridge.reconciles?'clear':'warning'}`}>{bridge.reconciles?'Reconciles':'Does not reconcile'}</span></div>
    <table className="bridgetable"><tbody>
      {bridge.lines.map((line,i)=><tr key={i} className={line.kind==='total'?'bridgetotal':''}>
        <td>{line.label}{line.source?<code className="cellref">{line.source}</code>:null}</td>
        <td className="bridgeamount">{signed(line.amount)}</td>
      </tr>)}
    </tbody></table>
    {bridge.notes&&bridge.notes.length?<ul className="reviewwarn">{bridge.notes.map((n,i)=><li key={i}>{n}</li>)}</ul>:null}
  </div>;
}

// The notes that belong to one row. They are shown beside the row, not in
// a cell that says "(+2 more)" and leaves the reader no way to see them, and
// each is marked for what it is: a question to answer, a limit on what could
// be checked, or a neutral fact.
export function RowWarnings({warnings}:{warnings:Note[]|string[]}){
  const notes=(warnings||[]).map(noteKind).filter((n:Note)=>n.text);
  if(!notes.length)return null;
  return <ul className="notes rowwarnings">{notes.map((n:Note,i:number)=>
    <li key={i} className={`note ${n.kind}`}><span className="notelabel">{NOTE_LABEL[n.kind]||'Note'}</span><span className="notetext">{n.text}</span></li>
  )}</ul>;
}

export type PreviewTableProps={
  preview:PreviewPayload;
  busy?:boolean;
  expanded:number|null;
  onToggle:(index:number)=>void;
  onConfirm:()=>void;
};

// A file with a handful of invoices is a document, and its arithmetic is the
// point -- so the breakdown starts open. A file with hundreds of rows is a
// table, and the breakdown is opt-in, so the preview stays scannable.
export function shouldExpand(count:number):boolean{
  return count<=3;
}

export function PreviewTable({preview,busy,expanded,onToggle,onConfirm}:PreviewTableProps){
  const rows=(preview.rows||[]).slice(0,8);
  const anyFuel=rows.some((r:ReviewRow)=>r.fuel_stated!==false&&(r.fuel_amount||r.fuel_percent));
  const anyMiles=rows.some((r:ReviewRow)=>r.miles);
  return <div className="preview">
    <div className="previewhead"><b>Preview · {preview.count} row{preview.count===1?'':'s'} · {preview.file_name}</b><span className="badge clear">{ENGINE_LABEL[preview.engine]||preview.engine}</span><button className="primary" onClick={onConfirm} disabled={busy}>Confirm and audit</button></div>
    <div className="tablewrap"><table><thead><tr><th>Invoice ref</th><th>Carrier</th><th>Date</th><th>Linehaul</th><th>Fuel</th>{anyMiles?<th>Miles</th>:null}<th>Total</th><th></th></tr></thead><tbody>
      {rows.map((r:ReviewRow,i:number)=>{
        const open=expanded===i;
        const warningCount=(r.warnings||[]).length;
        const hasDetail=!!r.bridge||warningCount>0;
        return <tr key={i} className="previewrow">
          <td><b>{r.reference}</b>{warningCount?<span className="warncount">{warningCount} note{warningCount===1?'':'s'}</span>:null}</td>
          <td>{r.carrier}</td>
          <td>{r.invoice_date||<span className="muted">not read</span>}</td>
          <td>{r.linehaul?<>{fmt(r.linehaul)}{r.linehaul_derived?<span className="muted"> (derived)</span>:null}</>:<span className="muted">not stated</span>}</td>
          <td>{anyFuel?fuelText(r):<span className="muted">not stated</span>}</td>
          {anyMiles?<td>{r.miles?`${r.miles.toLocaleString('en-US')} mi`:'—'}</td>:null}
          <td className="previewtotal">{fmt(r.billed_total)}</td>
          <td>{hasDetail?<button className="link bridgetoggle" onClick={()=>onToggle(i)} aria-expanded={open}>{open?'Hide detail':'Show detail'}</button>:null}</td>
        </tr>;
      })}
      {rows.map((r:ReviewRow,i:number)=>expanded===i?<tr key={`d${i}`} className="previewdetail"><td colSpan={8}>
        {r.bridge?<BridgeView bridge={r.bridge}/>:null}
        <RowWarnings warnings={r.warnings||[]}/>
      </td></tr>:null)}
    </tbody></table></div>
    {preview.count>rows.length&&<small className="muted">Showing the first {rows.length} of {preview.count} rows. Confirming audits all {preview.count}.</small>}
  </div>;
}

// The problems and notes a reviewer sees after choosing a file.
//
// The heading is the part that matters. A file that was read and turns out
// to hold no invoice is not a problem with the read, and saying "1 problem
// reading this file" would blame the file for something the reader did not
// do. The three outcomes -- a failed read, a file with no invoice in it,
// and rows that could not be imported -- each get their own heading.
export function UploadIssues({fileIssues,rowIssues}:{fileIssues:PreviewIssue[];rowIssues:PreviewIssue[]}){
  const blocking=fileIssues.filter(i=>i.blocking).length;
  const fileHeading=!blocking
    ? 'Notes on this read'
    : fileIssues.some(i=>i.code==='not_an_invoice')
      ? 'This file holds no invoice to audit'
      : `${blocking} problem${blocking===1?'':'s'} reading this file`;
  const rowBlocking=rowIssues.filter(i=>i.blocking).length;
  return <>
    {fileIssues.length>0&&<div className="issues" role="alert"><b>{fileHeading}</b><ul>{fileIssues.slice(0,6).map((i,k)=><IssueItem key={k} issue={i}/>)}</ul>{fileIssues.length>6&&<small className="muted">{fileIssues.length-6} more</small>}</div>}
    {rowIssues.length>0&&<div className="issues" role="status"><b>{rowBlocking?`${rowBlocking} row${rowBlocking===1?'':'s'} not imported`:'Notes on rows'}</b><ul>{rowIssues.slice(0,6).map((i,k)=><IssueItem key={k} issue={i}/>)}</ul>{rowIssues.length>6&&<small className="muted">{rowIssues.length-6} more</small>}</div>}
  </>;
}

function IssueItem({issue}:{issue:PreviewIssue}){
  return <li><span className="badge warning">{issue.code.replace(/_/g,' ')}</span>{issue.field?<code>{issue.field}</code>:null}{issue.row?<small>row {issue.row}</small>:null}{issue.message}{issue.hints&&issue.hints.length>0&&<ul className="hints">{issue.hints.map((h,j)=><li key={j}>{h}</li>)}</ul>}</li>;
}
