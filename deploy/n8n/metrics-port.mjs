// n8n 2.42.6 puts its metrics page on the port its editor uses, with no sign-in, and has no setting to move or lock it
// (ADR 0073). This makes n8n open metrics-page.cjs's port instead. With no WAB_N8N_METRICS_KEY it opens nothing and
// n8n counts nothing. The build fails unless the place to change is found exactly once.
// Usage: node metrics-port.mjs <n8n's folder>
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const file = join(process.argv[2], 'dist/metrics/prometheus/prometheus.service.js');
const from = [
  '            this.initCollectors(app);',
  '            this.mountMetricsEndpoint(app);',
].join('\n');
const to = [
  '            // ADR 0073: the page has a port and a key of its own, and is never on the editor\'s port.',
  '            if (require(\'/opt/wab/metrics-page.cjs\').openPort(prom_client_1.default.register))',
  '                this.initCollectors(app);',
].join('\n');

const source = readFileSync(file, 'utf8');
const found = source.split(from).length - 1;
if (found !== 1) throw new Error(`${file} has the place that mounts n8n's metrics page ${found} times, not once.`);
writeFileSync(file, source.replace(from, to));
console.log(`${file}: the metrics page moved to a port of its own.`);
