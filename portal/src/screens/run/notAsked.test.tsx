import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { runId } from '../../stream/brand'
import { parseEvent, type RunEvent } from '../../stream/parse'
import { emptyModel, foldAll, stationsOf, type PlanBlock } from './runModel'
import { RunLine } from './RunLine'
import { RunStage } from './RunStage'

const SAID = 'Nobody was asked. 12 records, and it asks above 20.'
const PLAN: PlanBlock[] = [
  { key: 'step_1', name: 'Find old tickets', kind: 'step', icon: 'read' },
  { key: 'step_2', name: 'Ask an Approver', kind: 'approval', icon: 'gate' },
  { key: 'step_3', name: 'Close tickets', kind: 'step', icon: 'write' },
]
const platform = { kind: 'platform', id: 'platform', display: 'Platform' }

function event(seq: number, kind: string, data: Record<string, unknown>, summary = ''): RunEvent {
  const result = parseEvent({ run_id: 'run_01JB9', seq, ts: '2026-12-07T01:00:00Z', actor: platform, summary, kind, data }, runId('run_01JB9'))
  if (!result.ok) throw new Error(result.problem)
  return result.event
}

const model = foldAll(emptyModel, [
  event(1, 'run_created', { started_by: 'alice', use_case_id: 'uc_1' }),
  event(2, 'not_asked', { step: 'Ask an Approver', records: 12, number: 20 }, SAID),
  event(3, 'run_succeeded', { outcome: 'written' }),
])
/** n8n's own record: it ran the Ask step and left by Yes, so it reads that step done. */
const RAN = { states: { 'Find old tickets': 'done' as const, 'Ask an Approver': 'done' as const, 'Close tickets': 'done' as const }, from_n8n: true }
const stations = stationsOf(model, PLAN, 'Started by Alice', RAN)
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

describe('a step nobody was asked at (ADR 0070, section 5)', () => {
  it('is drawn skipped and marked Not asked, even where n8n’s record says it ran, and never done', () => {
    const ask = stations.find((station) => station.label === 'Ask an Approver')
    expect(ask).toMatchObject({ state: 'skip', notAsked: true, under: { kind: 'note', text: 'Not asked' } })
    expect(stations.filter((station) => station.label !== 'Ask an Approver').every((station) => station.state === 'done' && station.notAsked !== true)).toBe(true)
  })

  it('draws the lines into and out of it solid on the step line', () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <RunLine stations={stations} arrivedLive={null} settled={null} />
      </MemoryRouter>,
    )
    expect([...html.matchAll(/data-link="(\w+)"/g)].map((match) => match[1])).toEqual(['solid', 'solid', 'solid'])
  })

  it('draws it on the stage grey, dashed and tagged Not asked, with solid lines each side, and says it to a screen reader', () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <RunStage stations={stations} arrivedLive={null} phase="succeeded" stopNote={null} />
      </MemoryRouter>,
    )
    expect([...html.matchAll(/data-link="(\w+)"/g)].map((match) => match[1])).toEqual(['solid', 'solid', 'solid'])
    expect(text(html)).toContain('Not asked')
    expect(html).toContain('class="visually-hidden">Not asked: ')
    expect(html).not.toContain('Skipped: ')
    expect([...html.matchAll(/<li [^>]*data-state="(\w+)"/g)].map((match) => match[1])).toEqual(['done', 'done', 'skip', 'done'])
  })
})
