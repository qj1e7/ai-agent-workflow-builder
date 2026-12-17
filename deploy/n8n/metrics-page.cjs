// n8n's metrics page, on a port and behind a key of its own (ADR 0073). n8n has no setting for either. It puts the page
// on the editor's port, open to anyone, and metrics-port.mjs makes it call openPort instead.
const { createHash, timingSafeEqual } = require('node:crypto');
const { createServer } = require('node:http');

const PORT = 9464;

// Two digests always have one length, so neither the time nor a refusal says anything about the key's length.
const digest = (text) => createHash('sha256').update(text).digest();

/** Opens the port and says true. Without WAB_N8N_METRICS_KEY it opens nothing and says false. */
exports.openPort = (register) => {
  const key = process.env.WAB_N8N_METRICS_KEY;
  if (!key) return false;
  if (!/^[!-~]{32,}$/.test(key)) {
    throw new Error('WAB_N8N_METRICS_KEY needs at least 32 letters, digits or symbols, with no space.');
  }
  const expected = digest(`Bearer ${key}`);
  createServer(async (req, res) => {
    const allowed = timingSafeEqual(digest(req.headers.authorization ?? ''), expected);
    if (!allowed || req.method !== 'GET' || req.url.split('?', 1)[0] !== '/metrics') {
      res.writeHead(404).end('Not Found');
      return;
    }
    try {
      const page = await register.metrics();
      res.writeHead(200, { 'Content-Type': register.contentType }).end(page);
    } catch (error) {
      // Some numbers come from n8n's database, so n8n reads as down while it can't reach that.
      console.error(`The metrics page could not read n8n's numbers: ${error.name}`);
      res.writeHead(500).end();
    }
  }).listen(PORT);
  return true;
};
