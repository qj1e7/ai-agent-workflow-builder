/// <reference types="node" />
import { readFileSync } from 'node:fs'
import useCase from '@contracts/fixtures/builder/use-case.json'
import failure from '@contracts/fixtures/runs/failure.json'
import success from '@contracts/fixtures/runs/success.json'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { BlockKind } from '../../api/types'
import { RunStage } from './RunStage'
import { emptyModel, foldWire, stationsOf, type Phase, type PlanBlock, type RunModel, type Station } from './runModel'

interface Raw {
  readonly run_id: string
  readonly seq: number
}

const PLAN: PlanBlock[] = useCase.plan.map((block) => ({ key: block.key, name: block.name, kind: block.kind as BlockKind }))

function replay(raw: readonly Raw[], upTo = Infinity): RunModel {
  const kept = raw.filter((item) => item.seq <= upTo)
  return foldWire(emptyModel, kept, kept[0]?.run_id ?? '')
}

const stationsAt = (raw: readonly Raw[], upTo = Infinity): Station[] => stationsOf(replay(raw, upTo), PLAN, 'Started by Alice')

function stage(stations: readonly Station[], phase: Phase['state'] = 'succeeded', stopNote: string | null = null): string {
  return renderToStaticMarkup(
    <MemoryRouter>
      <RunStage stations={stations} arrivedLive={null} phase={phase} stopNote={stopNote} />
    </MemoryRouter>,
  )
}

function withReducedMotion(reduce: boolean): void {
  vi.stubGlobal('window', { matchMedia: (query: string) => ({ matches: reduce && query === '(prefers-reduced-motion: reduce)' }) })
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const states = (html: string) => [...html.matchAll(/<li [^>]*data-state="(\w+)"/g)].map((match) => match[1])

afterEach(() => vi.unstubAllGlobals())

describe('the stage on a run that wrote its ticket', () => {
  const html = stage(stationsAt(success))

  it('draws the Planner above the steps, with its name', () => {
    expect(html).toContain('data-face="visor"')
    expect(text(html)).toContain('Planner')
  })

  it('lists every step, each with its state in the step line\'s words for a screen reader and none on screen', () => {
    expect(html).toContain('aria-label="Steps of this run"')
    expect(states(html)).toEqual(['done', 'done', 'done', 'done'])
    expect(html.match(/class="visually-hidden">Done: </g)).toHaveLength(4)
    expect(html).not.toMatch(/Waits for approval|At work/)
  })

  it('puts an Orb on each agent step and the icon on the others', () => {
    expect(html.match(/data-face="orb"/g)).toHaveLength(1)
  })

  it('draws the Planner smiling, since the run succeeded, and not for a run that was declined or expired', () => {
    expect(html).toMatch(/data-face="visor" data-state="success"/)
    for (const phase of ['rejected', 'expired', 'lost', 'skipped'] as const) expect(stage(line('done', 'done', 'no', 'skip'), phase)).toMatch(/data-face="visor" data-state="idle"/)
  })
})

/** A line of four steps in the given states, as the run line builds it from a finished run. */
function line(...states: Station['state'][]): Station[] {
  return stationsAt(success).map((station, index) => ({ ...station, state: states[index] ?? 'todo', face: 'idle', under: null }))
}

describe('the stage on a run that waits for approval', () => {
  const html = stage(line('done', 'done', 'wait', 'todo'), 'awaiting_approval')

  it('names the gate as waiting for a screen reader only, since the pill says it, marks it the current step, and draws the gate wire in amber', () => {
    expect(states(html)).toEqual(['done', 'done', 'wait', 'todo'])
    expect(html).toContain('class="visually-hidden">Waiting for approval: ')
    expect(text(html.replace(/<span class="visually-hidden">[^<]*<\/span>/g, ''))).not.toMatch(/Waits for approval|Waiting for approval/)
    expect(html).toContain('data-hand="gate"')
    expect(html).toMatch(/<li [^>]*data-state="wait"[^>]*aria-current="step"|<li [^>]*aria-current="step"[^>]*data-state="wait"/)
  })

  it('joins the steps with the step line\'s links: solid, then dashes into the gate that waits, then dots', () => {
    expect([...html.matchAll(/data-link="(\w+)"/g)].map((match) => match[1])).toEqual(['solid', 'wait', 'todo'])
  })

  it('draws the Planner looking up with a clock', () => {
    expect(html).toMatch(/data-face="visor" data-state="waiting"/)
  })
})

describe('the stage on a run that stopped', () => {
  const stopped = line('done', 'err', 'todo', 'todo')

  it('marks the stopped step, shows the reason under it instead of a state word, and keeps the Planner wire violet', () => {
    const html = stage(stopped, 'failed', 'GitHub did not answer.')
    expect(states(html)).toEqual(['done', 'err', 'todo', 'todo'])
    expect(html).toContain('class="visually-hidden">Stopped here: ')
    expect(text(html)).toContain('GitHub did not answer.')
    expect(html).toContain('data-hand="ai"')
    expect(html).not.toContain('data-hand="cut"')
    expect(html).toMatch(/data-face="visor" data-state="error"/)
  })

  it('opens with the work flowing into the stop, as the run line does', () => {
    withReducedMotion(false)
    const glows = [...stage(stopped, 'failed').matchAll(/data-glow="([^"]+)"/g)].map((match) => match[1])
    expect(glows).toEqual(['track:1', 'plan:1'])
  })

  it('draws the stop from a real failed run too', () => {
    expect(states(stage(stationsAt(failure)))).toContain('err')
  })
})

describe('a line longer than six steps', () => {
  it('falls back to the plain step line', () => {
    const six = stationsAt(success)
    const seven = Array.from({ length: 7 }, (_, index) => ({ ...six[index % six.length]!, key: `s${index}` }))
    const html = stage(seven)
    expect(html).not.toContain('data-stage')
    expect(html).toContain('aria-label="Steps of this run"')
    expect(html).not.toContain('data-face="visor"')
  })
})

describe('motion', () => {
  const stations = stationsAt(success)
  const css = readFileSync(new URL('./RunStage.module.css', import.meta.url), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
  const heads = (html: string) => html.match(/<path class="[^"]*\bhead\b[^"]*"|<path class="[^"]*_head_[^"]*"/g)?.length ?? 0

  it('plays the hand-offs and the opening when motion is allowed, with a token on each line', () => {
    withReducedMotion(false)
    const html = stage(stations)
    expect(html).toContain('data-glow=')
    expect(html).toContain('data-opening="true"')
    expect([...html.matchAll(/data-glow="([^"]+)"/g)].map((match) => match[1])).toEqual(['track:1', 'plan:1', 'track:2', 'plan:2', 'track:3'])
  })

  it('draws no token and no opening with reduced motion, and the same steps, words and arrowheads', () => {
    withReducedMotion(false)
    const moving = stage(stations)
    withReducedMotion(true)
    const still = stage(stations)
    expect(still).not.toContain('data-glow=')
    expect(still).not.toContain('data-opening')
    expect(still).not.toContain('data-moving')
    expect(still).not.toContain('data-ring')
    expect(still).not.toContain('data-play')
    expect(states(still)).toEqual(states(moving))
    expect(text(still)).toBe(text(moving.replace(/<button.*?<\/button>/, '')))
    expect(heads(still)).toBe(5)
    expect(heads(moving)).toBe(5)
  })

  it('gives every line an arrowhead, whatever state it is in', () => {
    withReducedMotion(true)
    expect(heads(stage(line('done', 'now', 'todo', 'todo'), 'working'))).toBe(5)
    expect(heads(stage(line('done', 'err', 'todo', 'todo'), 'failed'))).toBe(5)
  })

  it('keeps arrows flowing into a step at work and a gate that waits, and shows them for a moment into a step that has ended', () => {
    withReducedMotion(false)
    const marching = (html: string) => html.match(/<path class="[^"]*march[^"]*"/g)?.length ?? 0
    const worked = (html: string) => html.match(/data-worked/g)?.length ?? 0
    const keepFlowing = (html: string) => marching(html) - worked(html)
    expect(keepFlowing(stage(line('done', 'now', 'todo', 'todo'), 'working'))).toBe(1)
    expect(keepFlowing(stage(line('done', 'done', 'wait', 'todo'), 'awaiting_approval'))).toBe(1)
    expect(keepFlowing(stage(line('done', 'done', 'done', 'done')))).toBe(0)
    expect(worked(stage(line('done', 'done', 'done', 'done')))).toBe(3)
    expect(keepFlowing(stage(line('done', 'err', 'todo', 'todo'), 'failed'))).toBe(0)
    withReducedMotion(true)
    expect(marching(stage(line('done', 'now', 'todo', 'todo'), 'working'))).toBe(0)
  })

  it('pulses only a gate that waits, and only with motion', () => {
    withReducedMotion(false)
    expect(stage(line('done', 'done', 'wait', 'todo'), 'awaiting_approval').match(/data-ring/g)).toHaveLength(1)
    expect(stage(line('done', 'now', 'todo', 'todo'), 'working')).not.toContain('data-ring')
    expect(stage(line('done', 'done', 'done', 'done'))).not.toContain('data-ring')
  })

  it('keeps going only for a step at work or a gate that waits: the endless animations sit under those states and nowhere else', () => {
    const infinite = [...css.matchAll(/([^{}]+)\{[^}]*animation(?:-iteration-count)?:[^;}]*infinite[^}]*\}/g)].map((match) => match[1]?.trim().replace(/\s+/g, ' '))
    expect(infinite).toEqual([
      '.stage[data-moving] .now .spin',
      '.wait .pulse',
      ".wire[data-link='flow'] .march",
      ".wire[data-link='wait'] .march",
      '.now :global([data-face]), .now :global([data-face]) *',
    ])
    expect(css, 'a face outside a step at work works a few times, then rests').toMatch(/\.stage :global\(\[data-face\]\)[\s\S]*animation-iteration-count: 2 !important/)
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\)[\s\S]*animation: none !important/)
  })

  it('animates nothing but transform, opacity, offset-distance and stroke-dashoffset', () => {
    const keyframes = [...css.matchAll(/@keyframes [\w-]+ \{([\s\S]*?)\n\}/g)].flatMap((match) => [...(match[1] ?? '').matchAll(/^\s+([\w-]+):/gm)].map((property) => property[1]))
    expect([...new Set(keyframes)].sort()).toEqual(['offset-distance', 'opacity', 'stroke-dashoffset', 'transform'])
    expect(css).not.toMatch(/transition: (?!none)/)
  })
})

describe('Replay', () => {
  it('shows once the run is over and motion is allowed, with an icon and the word', () => {
    withReducedMotion(false)
    for (const [phase, stations] of [['succeeded', stationsAt(success)], ['failed', line('done', 'err', 'todo', 'todo')]] as const) {
      const html = stage(stations, phase)
      expect(html).toMatch(/<button[^>]*>[^]*<svg[^]*Replay<\/button>/)
    }
  })

  it('stays away while the run is going or waiting, and with reduced motion', () => {
    withReducedMotion(false)
    for (const phase of ['pending', 'working', 'proposed', 'awaiting_approval', 'acting'] as const) expect(text(stage(line('done', 'now', 'todo', 'todo'), phase))).not.toContain('Replay')
    withReducedMotion(true)
    expect(text(stage(stationsAt(success)))).not.toContain('Replay')
    expect(stage(stationsAt(success))).not.toContain('<button')
  })

  it('keeps clear of the Planner in a narrow stage by moving to a row of its own', () => {
    const css = readFileSync(new URL('./RunStage.module.css', import.meta.url), 'utf8')
    expect(css).toMatch(/@container stagewrap \(max-width: \d+px\)[^}]*\.replay[^}]*position: static/)
  })
})
