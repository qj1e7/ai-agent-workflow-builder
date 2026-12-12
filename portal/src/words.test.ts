import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'
import { describe, expect, it } from 'vitest'

const SRC = fileURLToPath(new URL('.', import.meta.url))

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return sourceFiles(path)
    return /\.tsx?$/.test(entry.name) && !/\.test\.tsx?$|\.d\.ts$/.test(entry.name) ? [path] : []
  })
}

/** Every string, template piece and JSX text in a file with a straight apostrophe between letters, or right after a placeholder (`${name}'s`), as "file:line: words". */
function straightApostrophes(path: string): string[] {
  const kind = path.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  const file = ts.createSourceFile(path, readFileSync(path, 'utf8'), ts.ScriptTarget.Latest, true, kind)
  const found: string[] = []
  const visit = (node: ts.Node) => {
    const words =
      ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) || ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node) || ts.isJsxText(node) ? node.text : null
    const afterPlaceholder = (ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) && /^'[a-z]/.test(node.text)
    if (words !== null && (/[A-Za-z]'[a-z]/.test(words) || afterPlaceholder)) found.push(`${relative(SRC, path)}:${file.getLineAndCharacterOfPosition(node.getStart()).line + 1}: ${words.trim().slice(0, 80)}`)
    ts.forEachChild(node, visit)
  }
  visit(file)
  return found
}

describe('the words the Portal writes', () => {
  it('spell every apostrophe curly, as the platform’s words do, so a word reads the same wherever it is shown', () => {
    expect(sourceFiles(SRC).flatMap(straightApostrophes)).toEqual([])
  })
})
