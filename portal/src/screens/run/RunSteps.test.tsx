import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { emptyModel, type Station } from './runModel'
import { RunStage } from './RunStage'
import { RunSteps, actorOf, pillOf } from './RunSteps'
import type { StepState } from '../../ui/StepLine'

const checker = { id: 'version_checker', display: 'Version checker' }
const station = (key: string, state: StepState, at: 'started' | 'agent' | 'gate' | 'write', extra: Partial<Station> = {}): Station => ({
  key,
  spot: at === 'agent' ? { at, index: 0 } : { at },
  label: key,
  icon: at === 'gate' ? 'gate' : at === 'write' ? 'write' : 'read',
  agent: null,
  state,
  face: 'idle',
  under: null,
  ...extra,
})
const line = (...states: StepState[]): Station[] => [
  station('Started by Alice', states[0] ?? 'done', 'started'),
  station('Read releases', states[1] ?? 'todo', 'agent', { agent: checker }),
  station('Ask an Approver', states[2] ?? 'todo', 'gate'),
  station('Write in Jira', states[3] ?? 'todo', 'write'),
]
const draw = (stations: Station[], phase: Parameters<typeof RunSteps>[0]['phase'], plannerTookPart = true, found: string | null = null) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <RunSteps stations={stations} model={emptyModel} nameOf={(id) => id} phase={phase} plannerTookPart={plannerTookPart} found={found} />
    </MemoryRouter>,
  )
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const states = (html: string) => [...html.matchAll(/<li [^>]*data-state="(\w+)"/g)].map((match) => match[1])
const hands = (html: string) => [...html.matchAll(/data-hand="([^"]+)"/g)].map((match) => match[1])

describe("a run's Steps list", () => {
  it('draws the stage between its heading and the cards, and the stage adds no list, state or hand-off of its own', () => {
    const stations = line('done', 'done', 'wait', 'todo')
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <RunSteps stations={stations} model={emptyModel} nameOf={(id) => id} phase="awaiting_approval" plannerTookPart stage={<RunStage stations={stations} phase="awaiting_approval" />} />
      </MemoryRouter>,
    )
    const heading = html.indexOf('id="run-steps-heading"')
    const picture = html.indexOf('data-stage')
    const cards = html.indexOf('aria-label="Steps of this run"')
    expect(heading).toBeGreaterThan(-1)
    expect(picture).toBeGreaterThan(heading)
    expect(cards).toBeGreaterThan(picture)
    expect(html.match(/aria-label="Steps of this run"/g)).toHaveLength(1)
    expect(states(html), 'the cards alone carry a state a test or a screen reader reads').toEqual(['done', 'done', 'wait', 'todo'])
    expect(hands(html).filter((hand) => !['gate', 'ai', 'cut'].includes(hand ?? '')), 'only the cards carry a hand-off row').toEqual(hands(draw(stations, 'awaiting_approval')))
  })

  it('draws a card for each step, in the run line’s states', () => {
    expect(states(draw(line('done', 'done', 'wait', 'todo'), 'awaiting_approval'))).toEqual(['done', 'done', 'wait', 'todo'])
  })

  it('names the agent at each step: the agent that joined, the Approvers at the gate, the writer at the write', () => {
    expect(line().map(actorOf)).toEqual([null, 'Version checker', 'Approver', 'Writer'])
    const html = draw(line('done', 'done', 'done', 'done'), 'succeeded')
    expect([...html.matchAll(/data-agent="([^"]+)"/g)].map((match) => match[1])).toEqual(['Version checker', 'Approver', 'Writer'])
  })

  it('draws a hand-off into each reached agent step: the Planner to the first agent, then agent to agent', () => {
    expect(hands(draw(line('done', 'done', 'done', 'done'), 'succeeded'))).toEqual(['Planner to Version checker', 'Version checker to Approver', 'Approver to Writer'])
  })

  it('draws no hand-off into a step the run has not reached, nor from a Planner that took no part', () => {
    expect(hands(draw(line('done', 'now', 'todo', 'todo'), 'working'))).toEqual(['Planner to Version checker'])
    expect(hands(draw(line('done', 'now', 'todo', 'todo'), 'working', false))).toEqual([])
  })

  it('marks the step the run stopped at, and says the steps after it did not run', () => {
    const html = draw(line('done', 'err', 'todo', 'todo'), 'failed')
    expect(states(html)).toEqual(['done', 'err', 'todo', 'todo'])
    expect(text(html)).toContain('Stopped')
    expect(text(html).match(/Did not run/g)).toHaveLength(2)
    expect(html).toContain('class="visually-hidden">Stopped here: ')
  })

  it('says a step not reached yet is not yet, while the run goes', () => {
    expect(pillOf(station('x', 'todo', 'write'), false).pill).toBe('Not yet')
    expect(pillOf(station('x', 'todo', 'write'), true).pill).toBe('Did not run')
  })

  it('puts the sentence the page says of what the run found under the last agent step that is done', () => {
    expect(text(draw(line('done', 'done', 'todo', 'todo'), 'working', true, 'Version 1.2.16 is out.'))).toContain('Version 1.2.16 is out.')
  })
})
