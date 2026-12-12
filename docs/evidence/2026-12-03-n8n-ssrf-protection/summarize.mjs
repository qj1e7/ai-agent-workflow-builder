// Prints one line per block of the probe workflow: what n8n's run data holds for it.
import { readFileSync } from 'node:fs';

// When a block fails the run, n8n prints more text after the JSON, so cut at the first close
// brace on a line of its own that ends a whole JSON value.
const text = readFileSync(process.argv[2], 'utf8');
const start = text.indexOf('{');
let data;
for (let end = text.indexOf('\n}', start); end !== -1 && !data; end = text.indexOf('\n}', end + 1)) {
  try {
    data = JSON.parse(text.slice(start, end + 2));
  } catch {}
}
if (!data) throw new Error('no JSON in the output');
const runData = data.data?.resultData?.runData ?? data.resultData?.runData ?? data.runData;
if (!runData) throw new Error('no runData in the output');

for (const name of Object.keys(runData).filter((n) => n !== 'Start').sort()) {
  const run = runData[name][0];
  const items = run.data?.main?.[0] ?? [];
  const first = items[0]?.json ?? {};
  let said;
  if (run.error) said = `ERROR ${run.error.message}`;
  else if (first.error) said = `REFUSED OR FAILED: ${first.error}`;
  else if (first.title) said = `FETCHED ${items.length} item(s), first "${first.title}"`;
  else said = `OK ${JSON.stringify(first).slice(0, 80)}`;
  console.log(`${name.padEnd(46)} ${said}`);
}
