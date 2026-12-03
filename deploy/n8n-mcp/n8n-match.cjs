// n8n-mcp's database as our pinned n8n's blocks (ADR 0060). It runs on n8n-mcp's own image, with
// its better-sqlite3.
//   node n8n-match.cjs finish <db> <bundled db> <n8n dir> <catalogue> <stamp>
//     after n8n-mcp's rebuild wrote <db> from the packages in <n8n dir>: keeps only the blocks and
//     versions our n8n serves, as <catalogue> lists them, takes each block's docs from
//     <bundled db>, and writes the stamp
//   node n8n-match.cjs list <db>
//     prints each block <db> holds, named as n8n names it, with every typeVersion n8n-mcp gives
//     it, the tool variants n8n-mcp made itself, and the digest of the blocks
'use strict';
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const Database = require('/app/node_modules/better-sqlite3');

// n8n-mcp names n8n-nodes-base.if "nodes-base.if". A block's own name has no dot.
function named(row) {
  return `${row.package_name}.${row.node_type.slice(row.node_type.lastIndexOf('.') + 1)}`;
}

// Its version rows, and the version on the block's own row, which get_node gives as the newest.
function listed(db) {
  const versions = new Map();
  for (const row of db.prepare('SELECT node_type, version FROM node_versions').all()) {
    versions.set(row.node_type, [...(versions.get(row.node_type) ?? []), Number(row.version)]);
  }
  const blocks = {};
  const variants = [];
  const rows = db.prepare('SELECT node_type, package_name, version, is_tool_variant FROM nodes').all();
  for (const row of rows.sort((a, b) => (named(a) < named(b) ? -1 : 1))) {
    const own = [...(versions.get(row.node_type) ?? []), Number(row.version)];
    blocks[named(row)] = [...new Set(own)].sort((a, b) => a - b);
    if (row.is_tool_variant === 1) variants.push(named(row));
  }
  const lines = Object.entries(blocks).map(([name, own]) => `${name} ${own.join(',')}\n`);
  const sha256 = crypto.createHash('sha256').update(lines.join('')).digest('hex');
  return { blocks, variants, sha256 };
}

function versionOf(dir) {
  return JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8')).version;
}

function served(cataloguePath, n8n) {
  const catalogue = JSON.parse(fs.readFileSync(cataloguePath, 'utf8'));
  if (catalogue.image.split('@')[0] !== `n8nio/n8n:${n8n}`) {
    throw new Error(`contracts/n8n/catalogue.json describes ${catalogue.image}, not n8n ${n8n}.`);
  }
  return new Map(
    Object.entries(catalogue.blocks).map(([name, block]) => [
      name,
      new Set(block.versions.flatMap((group) => group.versions)),
    ]),
  );
}

function finish(dbPath, bundledPath, n8nDir, cataloguePath, stampPath) {
  const n8n = versionOf(n8nDir);
  const ours = served(cataloguePath, n8n);
  const db = new Database(dbPath);
  const rowsOf = db.prepare('SELECT version, is_current_max FROM node_versions WHERE node_type = ?');
  const dropVersion = db.prepare('DELETE FROM node_versions WHERE node_type = ? AND version = ?');
  const dropVersions = db.prepare('DELETE FROM node_versions WHERE node_type = ?');
  const dropNode = db.prepare('DELETE FROM nodes WHERE node_type = ?');
  db.prepare('ATTACH DATABASE ? AS bundled').run(bundledPath);
  db.transaction(() => {
    // Community blocks, blocks NODES_EXCLUDE leaves out, and blocks n8n hides or makes only in a
    // module we turn off. A version the packages hold that n8n doesn't serve, as the AI Agent's
    // 2.3, a key whose own description says 2, 2.1 and 2.2, goes too, unless it is the newest.
    for (const row of db.prepare('SELECT node_type, package_name FROM nodes').all()) {
      const versions = ours.get(named(row));
      if (!versions) {
        dropVersions.run(row.node_type);
        dropNode.run(row.node_type);
        continue;
      }
      for (const version of rowsOf.all(row.node_type)) {
        if (versions.has(Number(version.version))) continue;
        if (version.is_current_max === 1) {
          throw new Error(`${named(row)} ${version.version} is the newest in n8n's packages, but our n8n doesn't serve it.`);
        }
        dropVersion.run(row.node_type, version.version);
      }
    }
    // The rebuild finds no n8n-docs checkout here, so it writes no docs. The bundled ones are
    // n8n's own pages for each block, kept as data, as the templates are.
    db.exec(`UPDATE nodes SET documentation =
      (SELECT b.documentation FROM bundled.nodes b WHERE b.node_type = nodes.node_type)
      WHERE documentation IS NULL`);
  })();
  db.exec('DETACH DATABASE bundled');
  db.exec("INSERT INTO nodes_fts(nodes_fts) VALUES('rebuild')");
  db.exec('VACUUM');
  const { blocks, sha256 } = listed(db);
  db.close();
  const modules = path.join(n8nDir, 'node_modules');
  const stamp = {
    n8n,
    'n8n-nodes-base': versionOf(path.join(modules, 'n8n-nodes-base')),
    '@n8n/n8n-nodes-langchain': versionOf(path.join(modules, '@n8n', 'n8n-nodes-langchain')),
    'n8n-mcp': versionOf('/app'),
    blocks: Object.keys(blocks).length,
    blocks_sha256: sha256,
  };
  fs.writeFileSync(stampPath, `${JSON.stringify(stamp, null, 2)}\n`);
  console.log(`n8n-mcp's database holds ${stamp.blocks} blocks of n8n ${n8n}.`);
}

const [command, ...args] = process.argv.slice(2);
if (command === 'finish' && args.length === 5) {
  finish(...args);
} else if (command === 'list' && args.length === 1) {
  console.log(JSON.stringify(listed(new Database(args[0], { readonly: true }))));
} else {
  console.error('usage: n8n-match.cjs finish <db> <bundled db> <n8n dir> <catalogue> <stamp> | list <db>');
  process.exit(2);
}
