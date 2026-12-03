/// <reference types="node" />
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, sep } from 'node:path'
import ts from 'typescript'
import { describe, expect, it } from 'vitest'

/**
 * ADR 0061 retired these words on 3 Dec 2026, and nothing a person meets may say them once the
 * deploy gate is built. This reads every string and JSX text the Portal's source holds, comments
 * and tests left out.
 *
 * STILL_HERE names each file that still says a retired phrase, with the phrases it says, as found
 * on 3 Dec 2026 (DEPLOY-GATE-PLAN.md, DG1). The unit that changes a file's words deletes its
 * phrases here, and the list only shrinks until DG15 empties it. Never add a line: a file that
 * starts saying a retired phrase fails, and so does a line for words its file no longer says.
 */
// Matched in any case, so a sentence that says "a set-up approval" counts.
const RETIRED = [
  'Send for approval',
  'one-time check',
  'Set-up approval',
  'Every write waits',
  'Turn back on',
  'Flags to accept',
  "can't write without approval",
  'Only our blocks',
]
// Matched as written: the block's old name. A sentence may still ask for approval.
const LABELS = ['Ask for approval']

const STILL_HERE: Record<string, string[]> = {
  'screens/drafted/SetUpApprovalPage.tsx': ['Set-up approval'],
  'screens/run/FixPanel.tsx': ['Turn back on'],
  'screens/run/words.ts': ['Ask for approval'],
  'screens/workflows/n8nChange.ts': ['Every write waits', 'Ask for approval', 'Only our blocks'],
  'screens/workflows/sandboxChange.ts': ['Send for approval'],
}

function retiredIn(words: string): string[] {
  const said = words.replace(/’/g, "'").replace(/\s+/g, ' ')
  return [...RETIRED.filter((phrase) => said.toLowerCase().includes(phrase.toLowerCase())), ...LABELS.filter((phrase) => said.includes(phrase))]
}

function sources(folder: string): string[] {
  return readdirSync(folder).flatMap((name) => {
    const path = join(folder, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.tsx?$/.test(name) && !/\.(test|spec)\.|\.d\.ts$/.test(name) ? [path] : []
  })
}

function wordsIn(path: string): string[] {
  const file = ts.createSourceFile(path, readFileSync(path, 'utf8'), ts.ScriptTarget.Latest, true, path.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const found: string[] = []
  const visit = (node: ts.Node) => {
    if (ts.isStringLiteralLike(node) || ts.isTemplateLiteralToken(node) || ts.isJsxText(node)) found.push(node.text)
    ts.forEachChild(node, visit)
  }
  visit(file)
  return found
}

function whatThePortalSays(): Map<string, Set<string>> {
  const files = sources(__dirname)
  expect(files.length).toBeGreaterThan(100)
  const said = new Map<string, Set<string>>()
  for (const path of files.sort()) {
    const found = new Set(wordsIn(path).flatMap(retiredIn))
    if (found.size > 0) said.set(relative(__dirname, path).split(sep).join('/'), found)
  }
  return said
}

describe('the Portal says no word ADR 0061 retired', () => {
  it('in a file STILL_HERE does not list for that word', () => {
    const unlisted = [...whatThePortalSays()].flatMap(([path, phrases]) =>
      [...phrases].filter((phrase) => !(STILL_HERE[path] ?? []).includes(phrase)).map((phrase) => `${path} says '${phrase}', which ADR 0061 retired. Use today's words.`),
    )
    expect(unlisted).toEqual([])
  })

  it('and STILL_HERE lists only words their file still says', () => {
    const said = whatThePortalSays()
    const cleared = Object.entries(STILL_HERE).flatMap(([path, phrases]) =>
      phrases.filter((phrase) => !said.get(path)?.has(phrase)).map((phrase) => `${path} no longer says '${phrase}'. Delete it from STILL_HERE.`),
    )
    expect(cleared).toEqual([])
  })

  it('catches the shapes it names', () => {
    const shapes: [string, string][] = [
      ['Send for approval', 'Send for approval'],
      ['Waiting for the set-up approval.', 'Set-up approval'],
      ['Bob approved the one-time check', 'one-time check'],
      ['Every write waits for an Approver.', 'Every write waits'],
      ['Ask for approval', 'Ask for approval'],
      ['Turn back on', 'Turn back on'],
      ['Flags to accept', 'Flags to accept'],
      ['This workflow can’t write without approval.', "can't write without approval"],
      ['Only our blocks may write.', 'Only our blocks'],
      ['Send for\n    approval', 'Send for approval'],
    ]
    for (const [words, found] of shapes) expect(retiredIn(words)).toEqual([found])
    for (const words of ['Deploy to live', 'Ask an Approver', 'It will ask for approval before it writes.', 'Turn it back on', 'Waiting for approval']) expect(retiredIn(words)).toEqual([])
  })
})
