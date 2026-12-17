// n8n's metrics page (ADR 0073), asked as Prometheus asks it, on our n8n image with the settings deploy/compose.yaml
// gives n8n, but SQLite for its database. It also runs workflows that try to read the key and the page.
//   N8N_IMAGE=wab/n8n:pack-smoke node --test deploy/n8n/metrics.test.mjs
// Needs Docker and the image, which scripts/pack-smoke.sh builds.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, describe, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  ask, bearer, docker, madeUpKey, onlyListed, pause, refused, samples, start,
} from '../../scripts/lib/metrics-page.mjs';

const deploy = fileURLToPath(new URL('..', import.meta.url));
const image = process.env.N8N_IMAGE || 'wab/n8n:pack-smoke';
const script = fileURLToPath(new URL('metrics-port.mjs', import.meta.url));
const N8N = '/usr/local/lib/node_modules/n8n';

// The labels n8n's requests carry, then those of the numbers n8n and its libraries always show.
const LABELS = {
  method: ['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'],
  status_code: /^[1-5]\d\d$/,
  le: /^(\+Inf|[\d.]+)$/,
  version: /^v\d+\.\d+\.\d+$/,
  major: /^\d+$/,
  minor: /^\d+$/,
  patch: /^\d+$/,
  kind: ['major', 'minor', 'incremental', 'weakcb'],
  space: /^[a-z_]+$/,
  type: /^[A-Za-z_]+$/,
  status: ['success', 'error'],
  outcome: ['interrupted', 'crash-resumed'],
  result: ['success', 'failure'],
  reason: ['instance_run_limit', 'user_run_limit'],
};

/** n8n's settings as compose renders them with this key, less its database. */
function settings(metricsKey) {
  const work = mkdtempSync(join(tmpdir(), 'n8n-metrics-'));
  try {
    const compose = readFileSync(join(deploy, 'compose.yaml'), 'utf8');
    const required = [...new Set([...compose.matchAll(/\$\{([A-Z0-9_]+):\?/g)].map(([, name]) => name))];
    const env = [...required.map((name) => `${name}=made-up`), `WAB_N8N_METRICS_KEY=${metricsKey}`];
    writeFileSync(join(work, 'env'), env.join('\n'));
    const files = ['--env-file', join(work, 'env'), '--file', join(deploy, 'compose.yaml')];
    const { services } = JSON.parse(docker('compose', ...files, 'config', '--format', 'json'));
    return Object.fromEntries(Object.entries(services.n8n.environment).filter(([name]) => !name.startsWith('DB_')));
  } finally {
    rmSync(work, { recursive: true });
  }
}

const n8n = (metricsKey) =>
  start({
    image,
    memory: '1g',
    // A silent system stops a read after a second here, not 30.
    env: { ...settings(metricsKey), WAB_REQUEST_TIMEOUT_SECONDS: '1' },
    // blocks-api is the one inside name n8n's blocks may call, so this test makes it lead to n8n itself.
    args: ['--add-host', 'blocks-api:127.0.0.1', '--add-host', 'n8n:127.0.0.1'],
    publicPort: 5678,
    health: '/healthz/readiness',
    seconds: 180,
  });

describe('with a key', () => {
  const key = madeUpKey();
  let box;
  let cookie;
  before(async () => {
    box = await n8n(key);
    const password = `Aa1${randomBytes(8).toString('hex')}`;
    const owner = { email: 'metrics@example.com', firstName: 'Metrics', lastName: 'Test', password };
    const setup = await rest('POST', '/owner/setup', owner);
    assert.equal(setup.status, 200, setup.text);
    cookie = setup.headers['set-cookie'][0].split(';')[0];
  });
  after(() => box?.remove());

  const rest = (method, path, body) =>
    ask(box.port, `/rest${path}`, {
      method,
      headers: { 'content-type': 'application/json', ...(cookie && { cookie }) },
      body: body && JSON.stringify(body),
    });
  const read = async () => {
    const answer = await ask(box.metrics, '/metrics', { headers: bearer(key) });
    assert.equal(answer.status, 200);
    return answer.text;
  };
  /** Runs a workflow of this one block by hand and gives n8n's whole record of the run. */
  const run = async (type, typeVersion, parameters) => {
    const trigger = { type: 'n8n-nodes-base.manualTrigger', typeVersion: 1, parameters: {} };
    const saved = await rest('POST', '/workflows', {
      name: 'Alice leaves the team',
      nodes: [
        { id: 'start', name: 'Run by hand', position: [0, 0], ...trigger },
        { id: 'block', name: 'Block', position: [220, 0], type, typeVersion, parameters },
      ],
      connections: { 'Run by hand': { main: [[{ node: 'Block', type: 'main', index: 0 }]] } },
      settings: { executionOrder: 'v1' },
    });
    assert.equal(saved.status, 200, saved.text);
    const ran = await rest('POST', `/workflows/${JSON.parse(saved.text).data.id}/run`, {
      destinationNode: { nodeName: 'Block', mode: 'inclusive' },
    });
    assert.equal(ran.status, 200, ran.text);
    for (let tries = 0; tries < 60; tries++) {
      const record = await rest('GET', `/executions/${JSON.parse(ran.text).data.executionId}`);
      if (record.status === 200 && JSON.parse(record.text).data.stoppedAt) return record.text;
      await pause(500);
    }
    return assert.fail('The run did not end in 30 seconds.');
  };
  const httpRequest = (url, authorization) =>
    run('n8n-nodes-base.httpRequest', 4.2, {
      url,
      ...(authorization && {
        sendHeaders: true,
        headerParameters: { parameters: [{ name: 'Authorization', value: authorization }] },
      }),
      options: {},
    });

  test('the page shows the requests and the default numbers', async () => {
    const answer = await ask(box.metrics, '/metrics', { headers: bearer(key) });
    assert.equal(answer.status, 200);
    assert.match(answer.headers['content-type'], /^text\/plain; version=0\.0\.4/);
    const names = new Set(samples(answer.text).map(({ name }) => name));
    assert.ok(names.has('n8n_http_request_duration_seconds_count'));
    assert.ok(names.has('n8n_process_resident_memory_bytes'));
    assert.ok(names.has('n8n_nodejs_eventloop_lag_p99_seconds'));
  });

  for (const [what, path, options] of refused(key)) {
    test(`port 9464 answers Not Found to ${what}`, async () => {
      const answer = await ask(box.metrics, path, options);
      assert.equal(answer.status, 404);
      assert.doesNotMatch(answer.text, /n8n_/);
    });
  }

  test("the editor's port has no metrics page, even with the key", async () => {
    const answer = await ask(box.port, '/metrics', { headers: bearer(key) });
    assert.equal(answer.status, 404);
    assert.doesNotMatch(answer.text, /n8n_/);
  });

  test("a block can't read the key", async () => {
    const asked = await run('n8n-nodes-base.set', 3.4, {
      mode: 'raw',
      jsonOutput: '={{ { "key": $env.WAB_N8N_METRICS_KEY } }}',
      options: {},
    });
    assert.match(asked, /access to env vars denied/);
    assert.ok(!asked.includes(key));

    const opened = await run('n8n-nodes-base.readWriteFile', 1, {
      operation: 'read',
      fileSelector: '/proc/self/environ',
      options: {},
    });
    assert.match(opened, /is not allowed/);
    assert.ok(!opened.includes(key));
  });

  test("a block can't reach the page at n8n's own address, even with the key", async () => {
    for (const host of ['localhost', '127.0.0.1', 'n8n']) {
      const record = await httpRequest(`http://${host}:9464/metrics`, `Bearer ${key}`);
      assert.match(record, /blocked/i);
      assert.doesNotMatch(record, /n8n_process_/);
    }
  });

  test('a block that could reach the port gets Not Found without the key', async () => {
    const record = await httpRequest('http://blocks-api:9464/metrics');
    assert.match(record, /404/);
    assert.doesNotMatch(record, /n8n_process_/);
  });

  test('a run that stops on a silent system adds no 5xx', async () => {
    docker('exec', '--detach', box.id, 'node', '-e', "require('net').createServer(() => {}).listen(9999)");
    const record = await httpRequest('http://blocks-api:9999/');
    assert.match(record, /timeout|aborted|timed out/i);
    const statuses = samples(await read())
      .filter(({ name }) => name === 'n8n_http_request_duration_seconds_count')
      .map(({ labels }) => labels.status_code);
    assert.ok(statuses.includes('200'));
    assert.deepEqual(statuses.filter((status) => status.startsWith('5')), []);
  });

  // Last, so the page has seen every request and run above.
  test('nothing names a workflow, a person or an address, only the labels on the list show', async () => {
    const page = await read();
    assert.doesNotMatch(page, /alice|example\.com|workflow_id|workflow_name|\/rest|webhook_path/i);
    onlyListed(page, LABELS);
  });
});

test('with no key the port stays shut and n8n runs as before', async () => {
  const box = await n8n('');
  try {
    assert.equal((await ask(box.port, '/metrics')).status, 404);
    const wget = docker('exec', box.id, 'sh', '-c', 'wget -Y off -qO- http://localhost:9464/metrics 2>&1; true');
    assert.match(wget, /Connection refused/);
  } finally {
    box.remove();
  }
});

test('a key too short to be one stops n8n, and says which setting', () => {
  const short = madeUpKey().slice(0, 31);
  const key = ['--env', `WAB_N8N_METRICS_KEY=${short}`];
  const started = spawnSync('docker', ['run', '--rm', '--memory', '1g', ...key, image], { encoding: 'utf8' });
  const said = started.stdout + started.stderr;
  assert.equal(started.status, 1);
  assert.match(said, /WAB_N8N_METRICS_KEY needs at least 32/);
  assert.ok(!said.includes(short));
});

describe('the build stops', () => {
  test('when n8n has no such file', () => {
    const empty = mkdtempSync(join(tmpdir(), 'n8n-metrics-'));
    const build = spawnSync(process.execPath, [script, empty], { encoding: 'utf8' });
    rmSync(empty, { recursive: true });
    assert.equal(build.status, 1);
    assert.match(build.stderr, /prometheus\.service\.js/);
  });

  test('when the place to change is gone, as it is once the image is built', () => {
    const asRoot = ['--user', '0', '--volume', `${script}:/tmp/metrics-port.mjs:ro`, '--entrypoint', 'node'];
    const build = spawnSync('docker', ['run', '--rm', ...asRoot, image, '/tmp/metrics-port.mjs', N8N], {
      encoding: 'utf8',
    });
    assert.equal(build.status, 1);
    assert.match(build.stderr, /0 times, not once/);
  });
});
