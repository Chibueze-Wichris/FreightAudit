// Render the audit-queue row exactly as the browser will, so the markup can
// be read and checked without a browser.
//
// Usage: node scripts/render-queue.mjs <audits.json>
//
// The payload is what `/audits` returned. The queue is where an invoice is
// reviewed after the upload is done, so this is where a note that still asks
// the reviewer something has to stay visible.
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {PreviewTable} from '../app/preview.tsx';

const invoices = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const invoice = Array.isArray(invoices) ? invoices[0] : invoices;

// The same helpers the queue row uses, so the harness renders the real
// markup rather than a copy of it.
const {noteKind, NOTE_LABEL} = await import('../app/preview.tsx');
const top = (invoice.notes || []).map(noteKind).filter((n) => n.text)
  .sort((a, b) => ({confirm: 0, unverifiable: 1, note: 2})[a.kind] - ({confirm: 0, unverifiable: 1, note: 2})[b.kind])[0];

const markup = renderToStaticMarkup(
  createElement('td', null,
    createElement('b', null, invoice.reference),
    top
      ? createElement('small', {className: `queuenote ${top.kind}`},
        createElement('span', {className: 'notelabel'}, NOTE_LABEL[top.kind] || 'Note'),
        createElement('span', {className: 'notetext'}, top.text))
      : null,
  ),
);

console.log(markup.replace(/></g, '>\n<'));

// And the preview, so both surfaces can be compared side by side.
const preview = JSON.parse(readFileSync(process.argv[3], 'utf8'));
const previewMarkup = renderToStaticMarkup(
  createElement(PreviewTable, {
    preview,
    busy: false,
    expanded: preview.count <= 3 ? 0 : null,
    onToggle: () => {},
    onConfirm: () => {},
  }),
);
console.log('\n--- preview ---');
console.log(previewMarkup.replace(/<\/tr>/g, '</tr>\n').replace(/></g, '>\n<'));
