// A forward proxy for the probe, standing in for compose.lockdown.yaml's egress proxy (DevNet's).
// It logs each request, then tunnels CONNECT and forwards plain http, resolving names itself.
import http from 'node:http';
import net from 'node:net';

const server = http.createServer((req, res) => {
  console.log(`[proxy] ${req.method} ${req.url}`);
  const target = new URL(req.url);
  const upstream = http.request(
    { host: target.hostname, port: target.port || 80, path: target.pathname + target.search, method: req.method, headers: req.headers },
    (answer) => {
      res.writeHead(answer.statusCode, answer.headers);
      answer.pipe(res);
    },
  );
  upstream.on('error', (e) => {
    res.writeHead(502);
    res.end(String(e));
  });
  req.pipe(upstream);
});
server.on('connect', (req, client, head) => {
  console.log(`[proxy] CONNECT ${req.url}`);
  const [host, port] = req.url.split(':');
  const upstream = net.connect(Number(port) || 443, host, () => {
    client.write('HTTP/1.1 200 Connection Established\r\n\r\n');
    upstream.write(head);
    upstream.pipe(client);
    client.pipe(upstream);
  });
  upstream.on('error', () => client.end('HTTP/1.1 502 Bad Gateway\r\n\r\n'));
});
server.listen(3128, () => console.log('[proxy] listening on 3128'));
