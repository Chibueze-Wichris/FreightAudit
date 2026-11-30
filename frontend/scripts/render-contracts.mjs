// Render the approved-terms label exactly as the contracts table will, so
// the markup can be read and checked without a browser.
//
// Usage: npx tsx scripts/render-contracts.mjs <contracts.json>
//
// The payload is what `/contracts` returned. A carrier that publishes a
// table of index bands must not be labelled with a single rate: a reviewer
// reading "27%" would believe a rate was approved when a table was.
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {fuelRateLabel} from '../app/preview.tsx';

const contracts = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const rows = Array.isArray(contracts) ? contracts : [contracts];

for (const contract of rows) {
  const label = fuelRateLabel(contract.terms || {});
  const page = renderToStaticMarkup(createElement('span', {className: 'fuelrate'}, label));
  console.log(`${contract.carrier} :: ${contract.status} :: ${page}`);
  if (contract.terms && contract.terms.summary) {
    console.log(`   ${contract.terms.summary}`);
  }
}
