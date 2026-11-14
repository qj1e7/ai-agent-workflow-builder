/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

/**
 * The stylesheets that draw Home's hero and chat, which grow on big screens. A stylesheet another page owns names only the classes
 * the chat borrows from it.
 */
const SCALED: Readonly<Record<string, 'all' | readonly string[]>> = {
  'screens/home/Planner.module.css': 'all',
  'screens/home/Home.module.css': 'all',
  'screens/home/PinnedLine.module.css': 'all',
  'screens/home/SetupCard.module.css': 'all',
  'screens/home/EditCard.module.css': 'all',
  'screens/home/PartsList.module.css': 'all',
  'screens/home/panels/Lists.module.css': 'all',
  'ui/Card.module.css': 'all',
  'ui/Button.module.css': 'all',
  'ui/Toast.module.css': 'all',
  'screens/run/RunLine.module.css': 'all',
  'screens/run/RunPage.module.css': ['pill'],
  'screens/software/Software.module.css': ['pill'],
  'screens/workflows/Workflows.module.css': ['pills', 'pill', 'largePills', 'changed'],
  'screens/run/panels.module.css': ['answers', 'bare', 'buttons', 'details', 'note', 'panel', 'error', 'okMark', 'report', 'sentNote'],
}

/** Properties that size a box or its type. Borders, outlines, shadows and motion keep their sizes. */
const SIZED = /^(font-size|line-height|(min-|max-)?(width|height)|padding(-[a-z-]+)?|margin(-[a-z-]+)?|gap|row-gap|column-gap|border(-[a-z]+)*-radius|flex|flex-basis|grid-template-(columns|rows)|grid-auto-(columns|rows)|top|right|bottom|left|inset(-[a-z-]+)?)$/
const SIZE = /(?<![\w.-])-?(?:\d*\.)?\d+(?:px|rem)(?!\w)|var\(--(?:space-\d|text-\d+|r-[a-z]+|radius-button|gutter)\)/g
const TIMES_SCALE = /calc\((?:-?(?:\d*\.)?\d+(?:px|rem)|var\(--[a-z0-9-]+\)) \* var\(--scale\)\)/g

interface Declaration {
  readonly at: readonly string[]
  readonly prop: string
  readonly value: string
}

/** Every declaration with the selectors and at-rules it sits under, outermost first. */
function declarationsOf(css: string): Declaration[] {
  const found: Declaration[] = []
  const at: string[] = []
  let text = ''
  const flush = () => {
    for (const part of text.split(';')) {
      const colon = part.indexOf(':')
      if (colon > 0 && at.length > 0) found.push({ at: [...at], prop: part.slice(0, colon).trim(), value: part.slice(colon + 1).trim() })
    }
    text = ''
  }
  for (const char of css.replace(/\/\*[\s\S]*?\*\//g, '')) {
    if (char === '{') {
      at.push(text.trim())
      text = ''
    } else if (char === '}') {
      flush()
      at.pop()
    } else text += char
  }
  return found
}

/** A rule inside a max-width media query or keyframes never draws above 1440 px, where --scale grows. */
const drawsWhenScaled = (at: readonly string[]) => !at.some((header) => /^@media[^{]*max-width/.test(header) || /^@(-webkit-)?keyframes/.test(header))

describe('Home’s hero and chat on big screens', () => {
  it('size everything in their stylesheets as the sketch’s size times --scale', () => {
    const bare: string[] = []
    for (const [file, classes] of Object.entries(SCALED)) {
      const css = readFileSync(fileURLToPath(new URL(`../${file}`, import.meta.url)), 'utf8')
      for (const { at, prop, value } of declarationsOf(css)) {
        const selector = at.at(-1) ?? ''
        if (!SIZED.test(prop) || !drawsWhenScaled(at)) continue
        if (classes !== 'all' && ![...selector.matchAll(/\.([\w-]+)/g)].some((match) => classes.includes(match[1] ?? ''))) continue
        const left = [...value.replace(TIMES_SCALE, '').matchAll(SIZE)].map((match) => match[0]).filter((size) => !/^-?0(px|rem)$/.test(size) && !/^999+px$/.test(size))
        if (left.length > 0) bare.push(`${file} ${selector} { ${prop}: ${value} }`)
      }
    }
    expect(bare).toEqual([])
  })
})
