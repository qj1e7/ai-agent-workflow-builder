import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import watchlist from '../../../../contracts/fixtures/builder/use-case.json'
import type { UseCaseView } from '../../api/types'
import draftedList from '../../../../contracts/fixtures/builder/drafted.list.json'
import type { DraftedItemView } from '../../api/types'
import type { StepDraw } from '../../ui/StepLine'
import { Board, NextUp } from './Board'
import { BOARD_SHOWN, boardOf } from './boardTiles'

const NOW = new Date('2026-11-27T01:00:00Z')
const base = watchlist as unknown as UseCaseView
const made = (id: string, over: Partial<UseCaseView> = {}): UseCaseView => ({ ...base, use_case_id: id, name: `Workflow ${id}`, last_run: null, needs_you: null, next_run_at: '2026-11-30T01:00:00Z', ...over })
const lastRun = (state: string, over: object = {}) =>
  ({ run_id: 'run_1', state, at: '2026-11-27T00:00:00Z', test: false, declined_by: null, decline_reason: null, approved_by: [], proposed: 0, written: 0, tickets: true, you_can_decide: false, you_can_open: false, retryable: false, reason: null, stop: null, outcome: 'nothing_to_write', ...over }) as UseCaseView['last_run']
const STEPS: StepDraw[] = [
  { key: 'a', name: 'Read versions', icon: 'read', state: 'done' },
  { key: 'b', name: 'Ask an Approver', icon: 'gate', state: 'wait' },
]

const draw = (useCases: UseCaseView[], steps = new Map<string, readonly StepDraw[]>(), heading = 'Your workflows') =>
  renderToStaticMarkup(
    <MemoryRouter>
      <Board board={boardOf(useCases, NOW)} steps={steps} now={NOW} heading={heading} nameOf={(id) => id} />
    </MemoryRouter>,
  )

describe('Home’s board', () => {
  it('draws a tile per workflow, each one link with its name, its one pill and its next run', () => {
    const html = draw([made('a'), made('b', { state: 'paused' })])
    expect(html.match(/<li/g)).toHaveLength(2)
    expect(html.match(/data-tone="/g)).toHaveLength(2)
    expect(html).toContain('Workflow a')
    expect(html).toContain('Next run')
    expect(html.match(/Next run/g)).toHaveLength(1)
  })

  it('draws the last run as the shared step line when it could be read, and then says only when it was', () => {
    const html = draw([made('a', { last_run: lastRun('awaiting_approval') })], new Map([['a', STEPS]]))
    expect(html).toContain('role="img"')
    expect(html).toContain('aria-label="Last run: Done: Read versions, Waiting for approval: Ask an Approver"')
    expect(html).not.toMatch(/nothing new/i)
  })

  it('draws no line, and no dots, when the run could not be read, and then says how the run went', () => {
    const html = draw([made('a', { last_run: lastRun('succeeded') })])
    expect(html).not.toContain('role="img"')
    expect(html).toMatch(/Today 8:00/)
    expect(html).toMatch(/Today 8:00: Changed nothing/)
  })

  it('says No runs yet before the first run, with no line', () => {
    const html = draw([made('a')])
    expect(html).toContain('No runs yet')
    expect(html).not.toContain('role="img"')
  })

  it('names the board by its heading and counts every workflow, even the ones it does not draw', () => {
    const many = Array.from({ length: BOARD_SHOWN + 2 }, (_, index) => made(`w${String(index)}`))
    const html = draw(many)
    expect(html).toContain(`Your workflows <span class="`)
    expect(html).toContain(String(BOARD_SHOWN + 2))
    expect(html).toContain('See all on Workflows')
    expect(draw([made('a')])).not.toContain('See all')
  })

  it('says why a workflow needs the person once, in Needs you: its tile has the pill and no sentence about the stop', () => {
    const html = draw([made('a', { needs_you: 'stopped', last_run: lastRun('failed', { stop: { at: '2026-11-27T00:00:00Z', what_happened: 'GitHub did not answer.' } }) })], new Map([['a', STEPS]]))
    expect(html, 'a stopped run no longer changes the state word (ADR 0066)').toContain('Live')
    expect(html).not.toContain('GitHub did not answer')
  })

  it('says how a run that did not stop went, beside the step line, so a run that changed nothing is not just a time (walk 17)', () => {
    const html = draw([made('a', { last_run: lastRun('succeeded', { outcome: 'nothing_to_write' }) })], new Map([['a', STEPS]]))
    expect(html).toMatch(/Last run<\/b><span>[^<]*: Changed nothing/)
  })
})

describe('the line that says nothing needs the person', () => {
  const line = (text: string | null, soon: UseCaseView[]) =>
    renderToStaticMarkup(
      <MemoryRouter>
        <NextUp title={text} next={soon.length ? { name: soon[0]?.name ?? '', when: 'Monday 9:00' } : null} />
      </MemoryRouter>,
    )

  it('says so, with the next run', () => {
    const html = line('Nothing needs you.', [made('a')])
    expect(html).toContain('Nothing needs you.')
    expect(html).toContain('Next run')
    expect(html).toContain('Workflow a')
    expect(html).toContain('Monday 9:00')
  })

  it('draws nothing where the page’s heading already says it, so there is no card with only a next run', () => {
    expect(line(null, [made('a')])).toBe('')
    expect(line(null, [])).toBe('')
  })
})

describe('a drafted workflow sent for approval on Home’s board', () => {
  const sent = (draftedList as { drafted: DraftedItemView[] }).drafted[1] as DraftedItemView
  const html = renderToStaticMarkup(
    <MemoryRouter>
      <Board board={boardOf([made('a')], NOW, [sent])} steps={new Map()} now={NOW} heading="Your workflows" nameOf={(id) => id} />
    </MemoryRouter>,
  )
  const tile = html.slice(html.indexOf(`data-drafted-id="${sent.drafted_id}"`))

  it('is a tile after the workflows, counted with them: the card’s own pill, and when it was sent for approval', () => {
    expect(html.match(/<li/g)).toHaveLength(2)
    expect(html).toMatch(/Your workflows <span[^>]*>2<\/span>/)
    expect(tile).toContain('Release check')
    expect(tile).toContain('>Waiting for approval<')
    expect(tile).toMatch(/>Sent for approval [^<]*9:03\.</)
  })

  it('never calls when it was sent its last run, since a draft has not run (walkthrough 3, D2-05)', () => {
    expect(tile).not.toContain('Last run')
  })

  it('opens its card in the chat, as its row on Workflows does', () => {
    expect(tile).toContain(`href="/?drafted=${sent.drafted_id}"`)
  })
})

