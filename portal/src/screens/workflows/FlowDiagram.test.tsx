import useCase from '@contracts/fixtures/builder/use-case.json'
import failure from '@contracts/fixtures/runs/failure.json'
import success from '@contracts/fixtures/runs/success.json'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { UseCaseView } from '../../api/types'
import { FlowDiagram } from './FlowDiagram'
import { flowOf } from './flow'

const UC = useCase as unknown as UseCaseView
const NOW = new Date('2026-11-04T15:00:00+08:00')
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const draw = (events: readonly unknown[] | null) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <FlowDiagram flow={flowOf(UC, events ? { runId: (events[0] as { run_id: string }).run_id, events, startedAt: '2026-11-04T00:00:00Z' } : null, NOW)} />
    </MemoryRouter>,
  )

describe('the flow diagram with no run', () => {
  const html = draw(null)

  it('has a Steps list of boxes with no heading of its own, and no time or state word', () => {
    expect(html).not.toMatch(/<h2/)
    expect(html).toContain('aria-label="Steps"')
    expect(html.match(/<li /g)).toHaveLength(4)
    expect(html).not.toMatch(/<li [^>]*data-state=/)
    expect(html).not.toMatch(/Not reached|last run/)
    expect(html).not.toContain('visually-hidden')
  })

  it('shows an Orb on the agent step and the icon on the others, each with its tag', () => {
    expect(html.match(/data-face="orb"/g)).toHaveLength(1)
    expect(text(html)).toContain('Reads only')
    expect(text(html)).toContain('Writes after approval')
    expect(text(html)).not.toMatch(/No system access|Waits for approval/)
  })
})

describe('the flow diagram with a run', () => {
  it("adds the last run's time to the heading, and draws no legend of the states", () => {
    const html = draw(success)
    expect(text(html)).toContain('Steps · last run today 8:00')
    expect(html).not.toContain('data-key')
  })

  it("says each box's state to a screen reader in the one word map", () => {
    const html = draw(success)
    expect(html.match(/class="visually-hidden">Done: </g)).toHaveLength(4)
  })

  it('puts a note under the stopped step', () => {
    const html = draw(failure)
    expect(html).toMatch(/data-note="err"/)
    expect(html).toContain('Stopped here')
  })

  it('puts a note under the gate that waits', () => {
    const html = draw(success.filter((event) => event.seq <= 15))
    expect(html).toMatch(/data-note="wait"[^>]*>[\s\S]*Waiting for approval/)
  })
})

describe('a narrow window', () => {
  const css = readFileSync(new URL('./FlowDiagram.module.css', import.meta.url), 'utf8')
  const narrow = /@media \(max-width: 640px\) \{([\s\S]*?)\n\}\n/.exec(css)?.[1] ?? ''

  it('stacks the steps in one column, so the strip never scrolls inside its card and no step is cut', () => {
    expect(narrow, 'a media query for a narrow window').not.toBe('')
    expect(narrow).toMatch(/\.scroll\s*\{[^}]*overflow-x:\s*visible/)
    expect(narrow).toMatch(/\.flow\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/)
  })
})

describe('a box with a note', () => {
  it('keeps its note in the same item as its box, in the box column, so it is never cut off', () => {
    const html = draw(failure)
    expect(html).toMatch(/<li [^>]*data-state="err"[^>]*>[\s\S]*?<p [^>]*data-note="err"/)
  })
})
