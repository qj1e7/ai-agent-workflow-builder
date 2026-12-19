/// <reference types="node" />
import { readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import indexHtml from '../../index.html?raw'
import { MOVE_MS, SMALL_MS } from '../screens/run/liveRun'
import { agentIdentity, KNOWN_AGENT_IDS } from './agents'
import { personTone } from './personTone'

// Vitest blanks a CSS import, even with ?raw.
const srcDir = fileURLToPath(new URL('..', import.meta.url))
const tokensCss = readFileSync(new URL('./tokens.css', import.meta.url), 'utf8')

type Tokens = ReadonlyMap<string, string>

function declarations(body: string): [string, string][] {
  return [...body.matchAll(/--([a-z0-9-]+)\s*:\s*([^;]+);/g)].map((match) => [match[1] ?? '', (match[2] ?? '').trim()])
}

function rulesAtTopLevel(css: string): { selector: string; body: string }[] {
  const rules: { selector: string; body: string }[] = []
  let depth = 0
  let selectorStart = 0
  let bodyStart = 0
  let selector = ''
  for (let index = 0; index < css.length; index += 1) {
    if (css[index] === '{') {
      if (depth === 0) {
        selector = css.slice(selectorStart, index).trim()
        bodyStart = index + 1
      }
      depth += 1
    } else if (css[index] === '}') {
      depth -= 1
      if (depth === 0) {
        rules.push({ selector, body: css.slice(bodyStart, index) })
        selectorStart = index + 1
      }
    }
  }
  return rules
}

const stripped = tokensCss.replace(/\/\*[\s\S]*?\*\//g, '')
const rules = rulesAtTopLevel(stripped)
const lightRules = rules.filter((rule) => rule.selector === ':root')
const darkRules = rules.filter((rule) => /\[data-theme|prefers-color-scheme/.test(rule.selector))
const light: Tokens = new Map(lightRules.flatMap((rule) => declarations(rule.body)))

function value(tokens: Tokens, name: string): string {
  const raw = tokens.get(name)
  if (raw === undefined) throw new Error(`--${name} is not declared in tokens.css`)
  return raw.replace(/var\(--([a-z0-9-]+)\)/g, (_match, inner: string) => value(tokens, inner))
}

function channels(tokens: Tokens, name: string): [number, number, number] {
  const hex = /^#([0-9a-f]{6})$/i.exec(value(tokens, name))?.[1]
  if (!hex) throw new Error(`--${name} is ${value(tokens, name)}, which is not a six-digit hex colour`)
  return [0, 2, 4].map((at) => parseInt(hex.slice(at, at + 2), 16)) as [number, number, number]
}

function luminance(rgb: readonly number[]): number {
  const [r = 0, g = 0, b = 0] = rgb.map((channel) => {
    const unit = channel / 255
    return unit <= 0.03928 ? unit / 12.92 : ((unit + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(tokens: Tokens, foreground: string, background: string): number {
  const [a, b] = [luminance(channels(tokens, foreground)), luminance(channels(tokens, background))]
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
}

const TEXT_ON: readonly (readonly [text: string, background: string])[] = [
  ...['bg-app', 'surface', 'subtle', 'sunk'].flatMap((ground) => [
    ['ink', ground],
    ['text-2', ground],
  ] as const),
  ['on-ink', 'action'],
  ['on-ink', 'action-hover'],
  ['action', 'surface'],
  ['action-hover', 'surface'],
  ['on-wait', 'wait'],
  ...(['ok', 'wait', 'stop', 'run', 'off', 'ai'] as const).flatMap((tone) => [
    [`${tone}-text`, `${tone}-bg`],
    [`${tone}-text`, 'surface'],
    [`${tone}-text`, 'bg-app'],
  ] as const),
  ['rail-text', 'rail-bg'],
  ['rail-text', 'rail-hover'],
  ['rail-active-text', 'rail-active'],
  ['rail-count-text', 'rail-count'],
  ['rail-hot-text', 'rail-hot'],
  ['rail-text', 'rail-active'],
  ['alert-text', 'alert-bg'],
  ['on-ink', 'teams'],
  ['on-ink', 'lead'],
  ...['surface', 'bg-app'].flatMap((ground) => [
    ['lead', ground],
    ['checker', ground],
    ['trouble', ground],
    ...[1, 2, 3, 4].map((n) => [`agent-${n}`, ground] as const),
  ] as const),
  ...[1, 2, 3, 4].flatMap((n) => [
    [`person-${n}-ink`, `person-${n}-bg`],
    ['face-ink', `agent-${n}-tint`],
  ] as const),
  ['face-ink', 'lead-tint'],
  ['face-ink', 'checker-tint'],
  ['face-ink', 'trouble-tint'],
  // The older names the screens still use, until each screen is redrawn.
  ['muted', 'bg'],
  ['muted', 'hair'],
  ['link', 'surface'],
  ['accent-ink', 'accent-soft'],
  ['info-ink', 'info-bg'],
  ['amber-ink', 'amber-soft'],
  ['red-ink', 'red-soft'],
  ['green-ink', 'green-soft'],
  ['on-amber', 'amber'],
]

/** Marks, rings and edges a person must see: 3:1 or more (WCAG 1.4.11). */
const MARK_ON: readonly (readonly [mark: string, background: string])[] = [
  ...['surface', 'bg-app', 'sunk'].map((ground) => ['focus', ground] as const),
  ['focus-on-rail', 'rail-bg'],
  ['focus-on-rail', 'rail-active'],
  ['edge', 'surface'],
  ['edge', 'bg-app'],
  ...['ok', 'wait-line', 'stop', 'run', 'off'].flatMap((mark) => [
    [mark, 'surface'],
    [mark, 'bg-app'],
  ] as const),
  ['on-status', 'ok'],
  ['on-status', 'stop'],
  ['on-status', 'off'],
  ['on-wait', 'wait'],
]

const TEXT_RATIO = 4.5
const RING_RATIO = 3

describe('the tokens', () => {
  it.each(TEXT_ON)('--%s on --%s is at least 4.5:1', (text, background) => {
    expect(contrast(light, text, background)).toBeGreaterThanOrEqual(TEXT_RATIO)
  })

  it.each(MARK_ON)('--%s on --%s is at least 3:1', (mark, background) => {
    expect(contrast(light, mark, background)).toBeGreaterThanOrEqual(RING_RATIO)
  })
})

describe('tokens.css', () => {
  it('has one :root block and no dark block', () => {
    expect(lightRules.length).toBe(1)
    expect(darkRules).toEqual([])
    expect(tokensCss).not.toMatch(/data-theme|prefers-color-scheme: dark/)
  })

  it('matches the single theme-color meta in index.html to the page background', () => {
    expect(/<meta name="theme-color" content="(#[0-9a-fA-F]{6})"/.exec(indexHtml)?.[1]?.toLowerCase()).toBe(value(light, 'bg-app'))
    expect(indexHtml.match(/name="theme-color"/g)).toHaveLength(1)
    expect(indexHtml).toContain('<meta name="color-scheme" content="light" />')
    expect(indexHtml).not.toContain('theme-boot')
  })

  it('defines every var(--x) that the stylesheets use, in tokens.css, in the same stylesheet or in a style a component sets', () => {
    const files = readdirSync(srcDir, { recursive: true, encoding: 'utf8' })
    const setByComponents = new Set(
      files
        .filter((file) => file.endsWith('.tsx') && !file.endsWith('.test.tsx'))
        .flatMap((file) => [...readFileSync(path.join(srcDir, file), 'utf8').matchAll(/'--([a-z0-9-]+)':/g)].map((match) => match[1] ?? '')),
    )
    const undefinedNames = new Set<string>()
    for (const file of files) {
      if (!file.endsWith('.css')) continue
      const css = readFileSync(path.join(srcDir, file), 'utf8')
      const local = new Set(declarations(css).map(([name]) => name))
      for (const match of css.matchAll(/var\(--([a-z0-9-]+)/g)) {
        const name = match[1] ?? ''
        if (!light.has(name) && !local.has(name) && !setByComponents.has(name)) undefinedNames.add(`--${name} in ${file}`)
      }
    }
    expect([...undefinedNames]).toEqual([])
  })

  it('defines every var(--x) that the TypeScript sources hand to a style', () => {
    const undefinedNames = new Set<string>()
    for (const file of readdirSync(srcDir, { recursive: true, encoding: 'utf8' })) {
      if (!/\.tsx?$/.test(file) || file.endsWith('.test.ts') || file.endsWith('.test.tsx')) continue
      const code = readFileSync(path.join(srcDir, file), 'utf8')
      for (const match of code.matchAll(/var\(--([a-z0-9-]+)/g)) {
        const name = match[1] ?? ''
        if (!light.has(name)) undefinedNames.add(`--${name} in ${file}`)
      }
    }
    expect([...undefinedNames]).toEqual([])
  })

  it('times the run page’s pacing with the same --move and --dur-small its CSS travels and lands with', () => {
    expect(value(light, 'move')).toBe(`${MOVE_MS}ms`)
    expect(value(light, 'dur-small')).toBe(`${SMALL_MS}ms`)
  })

  it('declares every token the agent faces and the initials draw from', () => {
    const names = new Set<string>()
    const ids = [...KNOWN_AGENT_IDS, ...Array.from({ length: 200 }, (_, index) => `agent_${index}`)]
    for (const id of ids) {
      const { hue, tint } = agentIdentity(id)
      for (const colour of [hue, tint]) names.add(/^var\(--([a-z0-9-]+)\)$/.exec(colour)?.[1] ?? colour)
    }
    for (let index = 0; index < 200; index += 1) {
      const { bg, ink } = personTone(`person ${index}`)
      for (const colour of [bg, ink]) names.add(/^var\(--([a-z0-9-]+)\)$/.exec(colour)?.[1] ?? colour)
    }
    names.add('face-ink')
    names.add('face-lens')
    const missing = [...names].filter((name) => !light.has(name))
    expect(missing).toEqual([])
  })
})

function innermostRules(css: string): { selectors: string[]; body: string }[] {
  return [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((match) => ({
    selectors: (match[1] ?? '').split(',').map((selector) => selector.trim()),
    body: match[2] ?? '',
  }))
}

describe('base.css', () => {
  it('stops under reduced motion every animation and transition, on the pseudo-elements the stylesheets move too', () => {
    const files = readdirSync(srcDir, { recursive: true, encoding: 'utf8' }).filter((file) => file.endsWith('.css'))
    const moved = new Set<string>()
    for (const file of files) {
      for (const rule of innermostRules(readFileSync(path.join(srcDir, file), 'utf8'))) {
        if (!/\b(animation|transition)(-name)?\s*:\s*(?!none)/.test(rule.body)) continue
        for (const selector of rule.selectors) for (const match of selector.matchAll(/::([a-z-]+)/g)) moved.add(match[1] ?? '')
      }
    }
    const base = readFileSync(new URL('./base.css', import.meta.url), 'utf8')
    const reduced = /@media \(prefers-reduced-motion: reduce\)\s*\{([\s\S]*?\})\s*\}/.exec(base)?.[1] ?? ''
    const stopped = innermostRules(reduced).find((rule) => /animation:\s*none !important/.test(rule.body) && /transition:\s*none !important/.test(rule.body))
    expect(stopped?.selectors).toContain('*')
    expect([...moved].filter((pseudo) => !stopped?.selectors.includes(`*::${pseudo}`))).toEqual([])
  })
})

// Every stylesheet in the Portal, so no screen keeps a size or weight of its own (ADR 0052).
const sheets = readdirSync(srcDir, { recursive: true, encoding: 'utf8' })
  .filter((file) => file.endsWith('.css') && !file.endsWith('tokens.css'))
  .map((file) => ({
    file,
    // The font's own weight range is how the browser loads it, not a weight the text is set in.
    css: readFileSync(path.join(srcDir, file), 'utf8')
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/@font-face\s*\{[^}]*\}/g, ''),
  }))

function offending(pattern: RegExp, allowed: RegExp): string[] {
  return sheets.flatMap(({ file, css }) =>
    [...css.matchAll(pattern)]
      .map((match) => (match[1] ?? '').trim())
      .filter((found) => !allowed.test(found))
      .map((found) => `${found} in ${file}`),
  )
}

describe('every stylesheet', () => {
  it('sets text only in the type tokens sizes and weights', () => {
    expect(offending(/font-size:\s*([^;]+);/g, /^(var\(--fs-(display|hero|hero-wide|pane-title|pane-title-narrow|title|h2|lead|head|h3|body|small|fine|tiny|pill|count|eyebrow|node|input|check)\)|inherit)$/)).toEqual([])
    expect(offending(/font-weight:\s*([^;]+);/g, /^(var\(--fw-(regular|text|medium|nav|button|semi|pill|on|bold|label|key|field|form|term|note|hero|chip|logo|hand|fact|node|summary|step)\)|inherit)$/)).toEqual([])
    expect(offending(/font:\s*([^;]+);/g, /^(inherit|var\(--fw-(regular|text|medium|nav|button|semi|pill|on|bold|label|key|field|form|term|note|hero|chip|logo|hand|fact|node|summary|step)\) var\(--fs-(display|hero|hero-wide|pane-title|pane-title-narrow|title|h2|lead|head|h3|body|small|fine|tiny|pill|count|eyebrow|node|input|check)\) var\(--font\))$/)).toEqual([])
  })

  it('names the sizes and weights the sketch uses', () => {
    expect(value(light, 'fs-display')).toBe('2.25rem')
    expect(value(light, 'fs-title')).toBe('clamp(1.4375rem, 2vw, 1.9375rem)')
    expect(value(light, 'fs-head')).toBe('1.0625rem')
    expect(value(light, 'fs-body')).toBe('0.9375rem')
    expect(value(light, 'fs-small')).toBe('0.875rem')
    expect(value(light, 'fs-tiny')).toBe('0.8125rem')
    expect([value(light, 'fw-regular'), value(light, 'fw-semi'), value(light, 'fw-bold')]).toEqual(['400', '575', '675'])
  })
})

describe('the rail’s two colours', () => {
  it('keeps --rail the light grey line the screens draw edges with, and --rail-bg a light ground, as Direction B draws it (ADR 0081)', () => {
    expect(luminance(channels(light, 'rail'))).toBeGreaterThan(0.5)
    expect(luminance(channels(light, 'rail-bg'))).toBeGreaterThan(0.9)
  })

  it('draws an unreached step, an idle node and a field’s edge as a light line, not as navy', () => {
    expect(contrast(light, 'rail', 'surface')).toBeLessThan(2)
  })
})

describe('the Planner’s box', () => {
  it('shows focus with an ink edge and a halo, because its field has no outline of its own', () => {
    const css = readFileSync(path.join(srcDir, 'screens/home/Planner.module.css'), 'utf8')
    const rule = /\.composer:focus-within\s*\{([^}]*)\}/.exec(css)?.[1] ?? ''
    expect(rule).toContain('border-color: var(--ink)')
    expect(rule).toContain('box-shadow: 0 0 0 3px var(--focus-halo)')
  })
})
