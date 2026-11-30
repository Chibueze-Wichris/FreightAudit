// Render the upload panel's problem block exactly as the browser will, so
// the markup can be read and checked without a browser.
//
// Usage: npx tsx scripts/render-issues.mjs <preview.json>
//
// The payload is what `/uploads/preview` returned for a file that was read
// and turned out to hold no invoice. This is the surface where a reader
// finds out what happened to their upload, so a heading that blames the
// file for something the reader did not do shows up here.
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {UploadIssues} from '../app/preview.tsx';

const preview = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const issues = preview.issues || [];
const fileIssues = issues.filter((i) => (i.scope ?? 'file') === 'file');
const rowIssues = issues.filter((i) => i.scope === 'row');

const markup = renderToStaticMarkup(
  createElement(UploadIssues, {fileIssues, rowIssues}),
);

console.log(markup.replace(/></g, '>\n<'));
