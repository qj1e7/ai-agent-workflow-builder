// Stands in for the platform's node routes inside the throwaway n8n container, on 127.0.0.1:5799.
// Every request is logged as one JSON line to /tmp/stub.log. calls/ask answers waiting with a
// request id; /changed/<exit> is where the blocks after each exit post, so the log shows which ran.
// POST /wake-and-kill sends a signed wake to n8n and kills n8n `delay_ms` after sending it.
import { createServer } from 'node:http';
import { appendFileSync } from 'node:fs';
import { execSync } from 'node:child_process';

let asks = 0;
const log = (entry) => appendFileSync('/tmp/stub.log', JSON.stringify({ at: Date.now(), ...entry }) + '\n');

createServer((req, res) => {
  let raw = '';
  req.on('data', (chunk) => (raw += chunk));
  req.on('end', () => {
    let body = null;
    try {
      body = raw ? JSON.parse(raw) : null;
    } catch {
      body = raw;
    }
    log({ method: req.method, path: req.url, body });
    const send = (status, answer) => {
      res.writeHead(status, { 'content-type': 'application/json' });
      res.end(JSON.stringify(answer));
    };
    if (req.url === '/internal/v1/n8n/calls/ask') {
      asks += 1;
      return send(200, { status: 'waiting', request_id: `req-${body.execution_id}-${asks}` });
    }
    if (req.url === '/wake-and-kill') {
      const sent = fetch(body.resume_url, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body.wake),
      }).then(
        async (r) => log({ wake_answered: r.status, text: (await r.text()).slice(0, 300) }),
        (e) => log({ wake_failed: String(e) }),
      );
      setTimeout(() => {
        const out = execSync("pids=$(pgrep -f '^n8n'); kill -9 $pids; echo killed $pids").toString().trim();
        log({ killed: out, delay_ms: body.delay_ms });
      }, body.delay_ms);
      void sent;
      return send(200, { ok: true });
    }
    return send(200, {});
  });
}).listen(5799, '0.0.0.0');
