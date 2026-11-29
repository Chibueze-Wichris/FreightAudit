// Render the upload preview exactly as the browser will, so the markup can be
// read and checked without a browser.
//
// Usage: node scripts/render-preview.mjs <preview.json>
//
// The payload is what `/uploads/preview` returned. Rendering it through the
// real component is the only way to see what a reviewer actually sees: the
// server-rendered page is the login screen, and the preview only exists once
// a file has been chosen.
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {PreviewTable} from '../app/preview.tsx';

const payload = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const markup = renderToStaticMarkup(
  createElement(PreviewTable, {
    preview: payload,
    busy: false,
    expanded: payload.count <= 3 ? 0 : null,
    onToggle: () => {},
    onConfirm: () => {},
  }),
);

// A little readability, so the output can be eyeballed as a table.
const text = markup
  .replace(/<\/tr>/g, '</tr>\n')
  .replace(/<\/table>/g, '</table>\n')
  .replace(/<\/div>/g, '</div>\n');
console.log(text.replace(/></g, '>\n<'));
