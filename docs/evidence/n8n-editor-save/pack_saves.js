// Runs inside the n8n container. For each case of one of our blocks, prints the parameters n8n
// runs it with, getNodeParameters(properties, parameters, true, false, node, type), and what its
// editor saves, the same call with false for defaults, as editor_save.js saves a layout.
const fs = require('fs');
const path = require('path');

const base = '/usr/local/lib/node_modules/n8n/node_modules/';
const { NodeHelpers } = require(base + 'n8n-workflow');
const ts = require(require.resolve('typescript', { paths: [base + '.pnpm/typescript@5.9.3/node_modules'] }));

function ourNodes(src, out) {
  for (const dir of ['', 'nodes']) {
    fs.mkdirSync(path.join(out, dir), { recursive: true });
    for (const file of fs.readdirSync(path.join(src, dir)).filter((f) => f.endsWith('.ts'))) {
      const code = fs.readFileSync(path.join(src, dir, file), 'utf8');
      const js = ts.transpileModule(code, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } });
      fs.writeFileSync(path.join(out, dir, file.replace(/\.ts$/, '.js')), js.outputText);
    }
  }
  const types = {};
  for (const file of fs.readdirSync(path.join(out, 'nodes'))) {
    for (const Node of Object.values(require(path.join(out, 'nodes', file))).filter((v) => typeof v === 'function')) {
      const { description } = new Node();
      types[`CUSTOM.${description.name}@${description.version}`] = description;
    }
  }
  return types;
}

const ours = ourNodes('/pack', '/tmp/pack');
const cases = JSON.parse(fs.readFileSync(0, 'utf8')).map(({ type, version, parameters }) => {
  const node = { name: 'Block', type, typeVersion: version, parameters };
  const description = ours[`${type}@${version}`];
  const ran = NodeHelpers.getNodeParameters(description.properties, parameters, true, false, node, description);
  const saved = NodeHelpers.getNodeParameters(description.properties, ran, false, false, node, description) ?? {};
  return { type, version, parameters, ran, saved };
});
const lines = cases.map((c) => '  ' + JSON.stringify(c));
console.log(`{"n8n": ${JSON.stringify(require(base + '../package.json').version)}, "cases": [\n${lines.join(',\n')}\n]}`);
