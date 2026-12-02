// A stand-in web server for the probe. It logs every request it gets, so a line in its log means
// a request from n8n arrived, and no line means n8n refused it before it left.
//   GET /feed               an RSS feed with one item
//   GET /redirect?to=URL    302 to URL
//   anything else           200 {} (stands in for platform-api's answer to our blocks)
import http from 'node:http';

const [name = 'server', port = '8080'] = process.argv.slice(2);
const feed = `<?xml version="1.0"?><rss version="2.0"><channel><title>${name}</title>` +
  `<item><title>reached ${name}</title><link>http://${name}/1</link></item></channel></rss>`;

http
  .createServer((req, res) => {
    const remote = req.socket.remoteAddress;
    console.log(`[${name}] ${req.method} ${req.url} from ${remote}`);
    const url = new URL(req.url, 'http://x');
    if (url.pathname === '/feed') {
      res.writeHead(200, { 'content-type': 'application/rss+xml' });
      res.end(feed);
    } else if (url.pathname === '/redirect') {
      res.writeHead(302, { location: url.searchParams.get('to') });
      res.end();
    } else {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end('{}');
    }
  })
  .listen(Number(port), () => console.log(`[${name}] listening on ${port}`));
