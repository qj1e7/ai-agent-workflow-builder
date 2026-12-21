import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import agentUseCase from '../../../../contracts/fixtures/cards/use-case.json'
import watchlistUseCase from '../../../../contracts/fixtures/builder/use-case.json'
import declinedWatchlist from '../../../../contracts/fixtures/builder/use-case.declined.json'
import { App } from '../../App'
import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import aliceHome from '../../../../contracts/fixtures/builder/home.alice.json'
import bobHome from '../../../../contracts/fixtures/builder/home.bob.json'
import questionHome from '../../../../contracts/fixtures/builder/home.alice.question.json'
import declinedHome from '../../../../contracts/fixtures/builder/home.alice.declined-test.json'
import capabilities from '../../../../contracts/fixtures/planner/capabilities.json'
import draftsFixture from '../../../../contracts/fixtures/builder/drafts.json'
import peopleList from '../../../../contracts/fixtures/people/list.json'
import type { DraftedItemView, DraftView, HomeOut, Me, PersonOut, ReplyView, TeamRequestView, UseCaseView } from '../../api/types'
import { filterFrom, type LastRun } from './workflow'
import { DRAFTS_UNREAD, LIST_STALE } from './WorkflowsPage'
import { needsTotal, pinnedOf } from '../home/home'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver'] }
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'] }
const CAROL: Me = { id: 'carol', display: 'Carol', roles: ['operator'] }
const TEAM = (peopleList.people as PersonOut[]).filter((person) => ['alice', 'bob', 'carol'].includes(person.id))

const WATCHLIST = watchlistUseCase as UseCaseView
const LANGGRAPH: UseCaseView = { ...(agentUseCase as UseCaseView), use_case_id: 'uc_lang', state: 'paused' }
const BUGS: UseCaseView = { ...(agentUseCase as UseCaseView), use_case_id: 'uc_bugs', name: 'Morning bug report check', instruction: 'Raise a ticket for each new bug report.' }
const lr = (change: Partial<LastRun>): LastRun => ({ run_id: 'run_x', state: 'succeeded', at: '2026-11-04T02:14:00Z', test: false, declined_by: null, decline_reason: null, approved_by: [], proposed: 0, written: 0, tickets: false, you_can_decide: false, you_can_open: false, retryable: false, reason: null, stop: null, ...change })
const AGENT_STOPPED = { at: '2026-11-04T02:14:00Z', what_happened: 'An agent could not finish its work.' }
const STOPPED_BUGS: UseCaseView = { ...BUGS, last_run: lr({ run_id: 'run_bugs', state: 'failed', retryable: true, reason: 'AgentError', stop: AGENT_STOPPED }) }
const WAITING_WATCHLIST: UseCaseView = { ...WATCHLIST, last_run: lr({ run_id: 'run_01JB8', state: 'awaiting_approval', proposed: 1, tickets: true }) }
const DECLINED_WATCHLIST = declinedWatchlist as UseCaseView

const NOW = new Date('2026-11-04T15:00:00+08:00')

interface Setup {
  readonly me?: Me
  readonly useCases?: UseCaseView[] | Error | 'loading'
  readonly state?: unknown
  readonly home?: HomeOut
  readonly drafts?: DraftView[]
  /** The drafted workflows not set up yet that the person described, as GET /api/v1/drafted-workflows lists them. */
  readonly drafted?: DraftedItemView[] | Error
  /** The use cases' last read failed after an earlier one worked. */
  readonly stale?: boolean
  /** The address's query, such as `?q=bug`. */
  readonly search?: string
  readonly request?: { readonly id: string; readonly data?: TeamRequestView | Error }
  /** Every request for the team, as GET /api/v1/team-requests lists them. */
  readonly teamRequests?: TeamRequestView[] | Error
  /** The page to open. Home reads the same Needs you, so a test can compare the two. */
  readonly path?: string
  /** The watchlist's workflow id, when there is a watchlist. */
  readonly watchlistId?: string
}

/** The platform answers for the person asking. In these tests only Bob may decide the waiting run. */
const asSeenBy = (me: Me, useCase: UseCaseView): UseCaseView =>
  useCase.last_run?.state === 'awaiting_approval'
    ? { ...useCase, needs_you: me.id === 'bob' ? 'approval' : null, last_run: { ...useCase.last_run, you_can_decide: me.id === 'bob' } }
    : useCase.last_run?.state === 'failed'
      ? { ...useCase, needs_you: me.id === 'alice' ? 'stopped' : null, last_run: { ...useCase.last_run, you_can_open: me.id === 'alice' } } // Only Alice started the stopped run.
      : useCase

function render({ me = ALICE, useCases = [STOPPED_BUGS, WAITING_WATCHLIST, LANGGRAPH], state, home, drafts, drafted, request, teamRequests, path = '/workflows', watchlistId, stale = false, search }: Setup = {}): string {
  const session = createDevSession(null)
  const scope = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', scope], me)
  queryClient.setQueryData(['people', scope], TEAM)
  queryClient.setQueryData(['capabilities', scope], capabilities)
  queryClient.setQueryData(['watchlist', scope], { software: [], ...(watchlistId ? { use_case_id: watchlistId } : {}) })
  if (home) queryClient.setQueryData(['home', scope], home)
  if (drafts) queryClient.setQueryData(['drafts', scope], drafts)
  if (drafted instanceof Error) queryClient.getQueryCache().build(queryClient, { queryKey: ['drafted', scope, 'list', null] }).setState({ status: 'error', error: drafted, fetchStatus: 'idle' })
  else if (drafted) queryClient.setQueryData(['drafted', scope, 'list', null], drafted)
  if (teamRequests instanceof Error) queryClient.getQueryCache().build(queryClient, { queryKey: ['team-requests', scope] }).setState({ status: 'error', error: teamRequests, fetchStatus: 'idle' })
  else if (teamRequests) queryClient.setQueryData(['team-requests', scope], teamRequests)
  if (request?.data instanceof Error) queryClient.getQueryCache().build(queryClient, { queryKey: ['team-request', scope, request.id] }).setState({ status: 'error', error: request.data, fetchStatus: 'idle' })
  else if (request?.data) queryClient.setQueryData(['team-request', scope, request.id], request.data)
  if (useCases instanceof Error) queryClient.getQueryCache().build(queryClient, { queryKey: ['use-cases', scope] }).setState({ status: 'error', error: useCases, fetchStatus: 'idle' })
  else if (useCases !== 'loading') queryClient.setQueryData(['use-cases', scope], useCases.map((useCase) => asSeenBy(me, useCase)))
  if (stale) queryClient.getQueryCache().find({ queryKey: ['use-cases', scope] })?.setState({ status: 'error', error: new ApiError(503, null), fetchStatus: 'idle' })
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[{ pathname: path, search: search ?? (request ? `?request=${request.id}` : ''), state }]}>
          <App now={() => NOW} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const mainOf = (html: string) => /<main\b[\s\S]*<\/main>/.exec(html)?.[0] ?? ''
function rowOf(html: string, id: string): string {
  return new RegExp(`<li[^>]*data-workflow-id="${id}"[\\s\\S]*?</li>`).exec(html)?.[0] ?? ''
}

describe('the Workflows list', () => {
  /** What the row says: its state, name, last run, schedule and next run, in the table's order. */
  const rowText = (html: string, id: string) => text(rowOf(html, id))

  it('shows each workflow as its name, one line and one of four pills: Draft, Waiting for approval, Live or Paused', () => {
    const html = render()
    const bugs = rowOf(html, 'uc_bugs')
    expect(bugs, 'a stopped last run leaves the state Live').toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
    expect(bugs).not.toMatch(/Stopped<\/span>/)
    expect(text(bugs), 'and the last-run line says it stopped, without the long reason').toContain('Last run Stopped today 10:14')
    expect(text(bugs)).not.toContain('An agent could not finish its work')
    expect(bugs).toMatch(/data-tone="bad"[^>]*>[\s\S]*Stopped today 10:14/)
    expect(text(bugs)).toContain('Morning bug report check')
    const watchlist = rowOf(html, 'uc_01JB7')
    expect(text(watchlist), 'a run waiting at Ask an Approver is said on the last-run line').toContain('Last run Today')
    expect(text(watchlist)).toContain('Waiting for approval')
    expect(watchlist).toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
    const paused = rowOf(html, 'uc_lang')
    expect(paused).toMatch(/data-life="paused"[^>]*>.*Paused<\/span>/)
  })

  it('reads Live for everyone while a run waits, and says it waits on the last-run line', () => {
    for (const me of [BOB, CAROL]) {
      expect(rowOf(render({ me }), 'uc_01JB7')).toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
      expect(text(rowOf(render({ me }), 'uc_01JB7'))).toContain('Last run Today')
      expect(text(rowOf(render({ me }), 'uc_01JB7'))).toContain('Waiting for approval')
    }
  })

  it('shows Carol and Alice the same Live state for a stopped run, said on the last-run line', () => {
    for (const me of [CAROL, ALICE]) {
      expect(rowOf(render({ me }), 'uc_bugs')).toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
      expect(text(rowOf(render({ me }), 'uc_bugs'))).toContain('Last run Stopped today 10:14')
    }
  })

  it('shows an Approver a stopped workflow as Live, with the stop on its last-run line', () => {
    expect(rowOf(render({ me: BOB }), 'uc_bugs')).toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
    expect(text(rowOf(render({ me: BOB }), 'uc_bugs'))).toContain('Last run Stopped today 10:14')
  })

  it('filters by the four states', () => {
    const many = Array.from({ length: 11 }, (_, n) => ({ ...BUGS, use_case_id: `uc_n${String(n)}`, name: `Workflow ${String(n)}` }))
    const filters = [...(/<div[^>]*aria-label="Show"[\s\S]*?<\/div>/.exec(mainOf(render({ useCases: many })))?.[0] ?? '').matchAll(/<button[^>]*>([^<]*)<\/button>/g)].map((m) => m[1])
    expect(filters).toEqual(['All', 'Live', 'Paused', 'Waiting for approval', 'Draft'])
  })

  it('says each row’s schedule and its last run, as the sketch does', () => {
    const html = render({ useCases: [{ ...BUGS, schedule: { day: 'every_day', at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null }, last_run: lr({ state: 'failed', at: '2026-11-04T00:00:00Z', reason: 'AgentError', stop: AGENT_STOPPED }) }] })
    expect(rowText(html, 'uc_bugs')).toContain('Runs Daily 8:00 Last run Stopped today 10:14')
  })

  it('says under its last run how many runs its schedule missed, as its page does', () => {
    const missed = { count: 2, first_at: '2026-11-02T00:00:41Z', last_at: '2026-11-03T00:00:41Z' }
    const html = render({ useCases: [{ ...BUGS, schedule: { day: 'every_day', at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null }, last_run: lr({ at: '2026-11-01T00:00:05Z' }), missed_runs: missed }] })
    expect(rowText(html, 'uc_bugs')).toMatch(/Last run .* Missed 2 runs/)
    expect(rowText(render({ useCases: [BUGS] }), 'uc_bugs')).not.toContain('Missed')
  })

  it('says why a run n8n would not start stopped, and when it last stopped, as the run and Needs you do', () => {
    const noStart = { at: '2026-11-04T04:06:57Z', what_happened: "The workflow has no Start from the Portal block, so the Portal couldn’t start it." }
    const html = render({ useCases: [{ ...BUGS, schedule: { day: 'every_day', at: '03:05', time_zone: 'Asia/Singapore', owner_name: null, held: null }, last_run: lr({ state: 'failed', at: '2026-11-02T06:53:05Z', reason: 'DispatchFailed', stop: noStart }) }] })
    expect(rowText(html, 'uc_bugs')).toContain('Runs Daily 3:05 Last run Stopped today 12:06')
    expect(rowText(html, 'uc_bugs'), 'the long reason stays on the workflow’s page').not.toContain('Start from the Portal')
  })

  it('says no schedule and no runs yet for a workflow that never ran, with only the Live or Paused pill', () => {
    const html = render({ useCases: [BUGS, LANGGRAPH] })
    expect(rowText(html, 'uc_bugs')).toContain('Runs Not scheduled Last run No runs yet')
    expect(rowOf(html, 'uc_bugs')).toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
  })

  it('names who declined, writes no ticket claim and gives no pill for it', () => {
    const html = render({ useCases: [DECLINED_WATCHLIST] })
    expect(rowText(html, 'uc_01JB7')).toMatch(/Last run Thu 5 Nov · Declined by Bob\. Nothing was written\./)
    expect(rowOf(html, 'uc_01JB7')).toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
    expect(text(rowOf(html, 'uc_01JB7'))).not.toContain('Test run')
  })

  it('says a test run in the last run, with no mark of its own beside the status', () => {
    const tried = { ...BUGS, last_run: lr({ state: 'awaiting_approval', test: true, proposed: 1, tickets: true }) }
    expect(rowText(render({ useCases: [tried] }), 'uc_bugs')).toContain('Last run Today 10:14 · Waiting for approval')
  })

  it('shows Paused for a paused workflow, whatever its last run, unless Home has a row for it, and keeps that run in the line', () => {
    const paused = { ...STOPPED_BUGS, state: 'paused' } as UseCaseView
    const html = render({ me: CAROL, useCases: [paused] })
    expect(rowOf(html, 'uc_bugs')).toMatch(/data-life="paused"[^>]*>.*Paused<\/span>/)
    expect(rowText(html, 'uc_bugs')).toMatch(/Last run Stopped today 10:14/)
    expect(rowOf(render({ useCases: [paused] }), 'uc_bugs'), 'Home’s Needs you is no state: the pill stays Paused').toMatch(/data-life="paused"[^>]*>.*Paused<\/span>/)
  })

  it('reads the same for an Approver as for an Operator', () => {
    expect(rowText(render({ me: BOB, useCases: [DECLINED_WATCHLIST] }), 'uc_01JB7')).toBe(rowText(render({ me: ALICE, useCases: [DECLINED_WATCHLIST] }), 'uc_01JB7'))
  })

  it('is one link for the whole row: the workflow’s page, the watchlist’s too', () => {
    const html = render()
    expect(rowOf(html, 'uc_bugs')).toMatch(/<a[^>]*href="\/workflows\/uc_bugs"[^>]*>/)
    expect(rowOf(html, 'uc_01JB7')).toMatch(/<a[^>]*href="\/workflows\/uc_01JB7"[^>]*>/)
    expect(rowOf(html, 'uc_bugs')).not.toContain('<button')
  })

  it('puts the rows that need you first, and puts a button in none of them', () => {
    const forCarol = render({ me: CAROL })
    expect([...forCarol.matchAll(/data-workflow-id="([^"]+)"/g)].map((m) => m[1])).toEqual(['uc_bugs', 'uc_01JB7', 'uc_lang'])
    const forBob = render({ me: BOB })
    expect([...forBob.matchAll(/data-workflow-id="([^"]+)"/g)].map((m) => m[1])).toEqual(['uc_01JB7', 'uc_bugs', 'uc_lang'])
    expect(text(rowOf(forBob, 'uc_01JB7'))).not.toContain('Review and decide')
    expect(text(rowOf(forCarol, 'uc_bugs'))).not.toContain('See why it stopped')
  })

  it('draws no agent faces and no step details in a row', () => {
    const main = mainOf(render())
    expect(main).not.toContain('data-state=')
    expect(main).not.toContain('/agents/')
  })

  it('has no lead sentence under the title, and the search and the filters above the list, as the prototype has them', () => {
    const main = mainOf(render())
    expect(main).toContain('id="find-workflows"')
    expect(main).toContain('aria-pressed')
    expect(text(main)).not.toContain('The jobs that run by themselves')
  })

  it('keeps the search and the filters for a long list too', () => {
    const many = Array.from({ length: 11 }, (_, n) => ({ ...BUGS, use_case_id: `uc_n${String(n)}`, name: `Workflow ${String(n)}` }))
    const main = mainOf(render({ useCases: many }))
    expect(main).toContain('id="find-workflows"')
    expect(main).toContain('aria-pressed')
  })

  it('looks the same to an Approver, and has no change controls', () => {
    const main = text(mainOf(render({ me: BOB })))
    expect(main).toContain('Morning bug report check')
    expect(main).not.toMatch(/\bPause\b|\bResume\b|\bDelete\b|Run now/)
  })

  it('is read only for an Approver: one note names the Operators, and nothing changes anything or is dead', () => {
    const html = mainOf(render({ me: BOB }))
    expect(text(html).match(/Only Operators change/g)).toHaveLength(1)
    expect(text(html)).toContain('Only Operators change workflows. Ask Alice or Carol.')
    expect(html).not.toMatch(/disabled=""|aria-disabled="true"/)
    expect(text(html)).not.toMatch(/\bPause\b|\bResume\b|\bDelete\b|Run now|Discard|Change schedule/)
  })

  it('shows an Operator no such note, and an Approver none on an empty list, which says who sets workflows up', () => {
    expect(text(mainOf(render()))).not.toContain('Only Operators change')
    expect(text(mainOf(render({ me: CAROL })))).not.toContain('Only Operators change')
    expect(text(mainOf(render({ me: BOB, useCases: [] })))).not.toContain('Only Operators change')
  })

  it('says when there is nothing yet, in words for the person reading', () => {
    expect(text(mainOf(render({ useCases: [] })))).toContain('Nothing here yet Watch software on the Watchlist, or ask the Planner in the chat. Its checks show up here.')
    expect(text(mainOf(render({ useCases: [], me: BOB })))).toContain('Operators set up workflows, and you approve their changes.')
  })

  it('says the list could not be loaded and offers Try again', () => {
    const main = text(mainOf(render({ useCases: new ApiError(503, null) })))
    expect(main).toContain('The workflows could not be loaded.')
    expect(main).toContain('Try again')
  })
})

describe('the Workflows table', () => {
  const SCHEDULED_STOPPED: UseCaseView = { ...BUGS, schedule: { day: 'every_day', at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null }, next_run_at: '2026-11-05T00:00:00Z', last_run: lr({ state: 'failed', at: '2026-11-04T00:00:00Z', reason: 'AgentError', stop: AGENT_STOPPED }) }

  it('gives each row a tool tile, its name with its schedule under it, its last run, its state and an arrow, in that order', () => {
    const row = rowOf(render({ useCases: [SCHEDULED_STOPPED] }), 'uc_bugs')
    const order = ['class="_tile_', '<b id', 'Daily 8:00', 'Stopped today 10:14', 'Live', 'm9 6 6 6-6 6'].map((needle) => row.search(needle.replace('_', '[^"]*')))
    expect(order.every((at) => at >= 0)).toBe(true)
    expect(order).toEqual([...order].sort((a, b) => a - b))
    expect(row, 'the agents name GitHub, so the tile says so').toContain('data-tool="GitHub"')
  })

  it('gives a row its last run and its schedule as separate facts, and has no table head', () => {
    const html = render({ useCases: [SCHEDULED_STOPPED] })
    const row = text(rowOf(html, 'uc_bugs'))
    expect(row).toContain('Daily 8:00')
    expect(row).toContain('Stopped today 10:14')
    expect(html).not.toContain('data-table-head')
  })

  it('marks a stopped last run on the failing fact, with a mark and the red tone, not in the grey prose', () => {
    const row = rowOf(render({ useCases: [SCHEDULED_STOPPED] }), 'uc_bugs')
    expect(row).toMatch(/data-tone="bad"[^>]*>[\s\S]*<svg[\s\S]*Stopped today 10:14/)
  })

  it('says a workflow that never ran has no runs yet and is not scheduled', () => {
    const row = text(rowOf(render({ useCases: [BUGS] }), 'uc_bugs'))
    expect(row, 'the same words to the eye and to a screen reader').toContain('Last run No runs yet')
    expect(row).toContain('Runs Not scheduled')
  })

  it('names each fact for a screen reader: the row link’s description carries the state, Runs and Last run, and no label is hidden from it', () => {
    const row = rowOf(render({ useCases: [SCHEDULED_STOPPED] }), 'uc_bugs')
    expect(row).not.toMatch(/cellLabel[^"]*"[^>]*aria-hidden/)
    const described = /<a[^>]*aria-describedby="([^"]+)"/.exec(row)?.[1] ?? ''
    const said = described
      .split(' ')
      .map((id) => text(new RegExp(`<span id="${id}"[^>]*>([\\s\\S]*?)</span></span>|<span id="${id}"[^>]*>([\\s\\S]*?)</span>`).exec(row)?.[0] ?? ''))
      .join(' ')
    expect(said).toContain('Runs')
    expect(said).toContain('Last run')
    expect(said).toContain('Live')
  })

  it('gives a workflow with a test run one state mark, not Test run beside it', () => {
    const tried = { ...BUGS, last_run: lr({ state: 'awaiting_approval', test: true, proposed: 1, tickets: true }) }
    const row = rowOf(render({ useCases: [tried] }), 'uc_bugs')
    expect(text(row)).not.toContain('Test run')
    expect(row.match(/data-life=/g)).toHaveLength(1)
  })
})

describe('after a delete', () => {
  const deleted = { deleted: { id: 'uc_gone', name: 'Stale ticket nudge' } }

  it('says what was deleted, with Undo and no time limit', () => {
    const html = render({ state: deleted })
    expect(text(html)).toContain('Deleted Stale ticket nudge.')
    expect(html).toMatch(/<button[^>]*id="toast-undo"[^>]*>Undo<\/button>/)
    expect(html).toContain('aria-label="Dismiss"')
  })

  it('tells the shell that the page moves focus itself, so focus can go to Undo', () => {
    const heading = (html: string) => /<h1\b[^>]*>/.exec(html)?.[0] ?? ''
    expect(heading(render({ state: deleted }))).toContain('data-page-moves-focus')
    expect(heading(render())).not.toContain('data-page-moves-focus')
  })

  it('draws the heading the same while the list loads and once it has loaded, so the shell’s focus stays on it', () => {
    const heading = (html: string) => /<h1\b[^>]*>[\s\S]*?<\/h1>/.exec(mainOf(html))?.[0] ?? ''
    for (const state of [undefined, deleted]) {
      const loading = render({ state, useCases: 'loading' })
      expect(text(mainOf(loading))).toContain('Loading the workflows')
      expect(heading(loading), JSON.stringify(state)).toBe(heading(render({ state })))
    }
  })

  it('shows no message on an ordinary visit', () => {
    expect(render()).not.toContain('toast-undo')
  })
})

const navNames = (html: string) =>
  [...html.matchAll(/<nav\b[^>]*aria-label="Browse"[^>]*>([\s\S]*?)<\/nav>/g)].flatMap((nav) => [...(nav[1] ?? '').matchAll(/<a\b([^>]*)>/g)].map((a) => /aria-label="([^"]*)"/.exec(a[1] ?? '')?.[1] ?? ''))
const primaries = (html: string) => (html.match(/<(?:a|button)\b[^>]*class="[^"]*_primary_[^"]*"[^>]*>/g) ?? []).length
const labelsOf = (html: string, ...label: string[]) => label.flatMap((words) => [...html.matchAll(new RegExp(`>${words}<`, 'g'))])

describe('each row', () => {
  const links = (html: string, id: string) => [...rowOf(html, id).matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>/g)].map((m) => m[1])

  it('has one link, to the workflow’s page, and no Explain, for an Operator and for an Approver', () => {
    for (const me of [ALICE, BOB]) {
      const html = render({ me, useCases: [STOPPED_BUGS, LANGGRAPH] })
      expect(links(html, 'uc_bugs'), me.id).toEqual(['/workflows/uc_bugs'])
      expect(links(html, 'uc_lang'), me.id).toEqual(['/workflows/uc_lang'])
      expect(text(mainOf(html)), me.id).not.toMatch(/\bExplain\b/)
      expect(mainOf(html), me.id).not.toContain('/explain')
    }
  })

  it('opens the Software watchlist’s workflow page, with no Explain beside it', () => {
    const html = render({ useCases: [WAITING_WATCHLIST] })
    expect(links(html, 'uc_01JB7')).toEqual(['/workflows/uc_01JB7'])
    expect(text(rowOf(html, 'uc_01JB7'))).not.toMatch(/\bExplain\b/)
  })
})

describe('Workflows has no main button of its own to press', () => {
  it('keeps every row a link, and offers no primary button even while a run has stopped', () => {
    const html = render({ home: aliceHome as HomeOut, useCases: [{ ...WATCHLIST, last_run: lr({ run_id: 'run_01JB9', state: 'failed', retryable: true, reason: 'AgentError' }) }] })
    expect(primaries(/<ul[^>]*aria-label="Workflows"[\s\S]*?<\/ul>/.exec(mainOf(html))?.[0] ?? ''), 'a row has no primary button').toBe(0)
    expect(rowOf(html, 'uc_01JB7')).not.toMatch(/See why it stopped|Review and decide|Retry/)
  })

  it('draws no approval to decide on, since Needs you is only on Home', () => {
    const html = render({ me: BOB, home: bobHome as HomeOut })
    expect(primaries(mainOf(html))).toBe(0)
    expect(mainOf(html)).not.toMatch(/data-home-item=/)
    expect(labelsOf(html, 'Review and decide')).toHaveLength(0)
  })
})

describe('New workflow', () => {
  it('opens the Planner, which is Home, for an Operator, as the page’s one main button, as Direction B draws it', () => {
    const html = mainOf(render({ me: ALICE }))
    expect([...html.matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>(?:<svg[\s\S]*?<\/svg>)?\s*New workflow\s*<\/a>/g)].map((m) => m[1])).toEqual(['/'])
    expect(primaries(html)).toBe(1)
  })

  it('shares the heading’s row, with no All workflows sub-heading but the list still named', () => {
    const html = mainOf(render({ me: ALICE }))
    const head = /<div class="[^"]*_head_[^"]*">[\s\S]*?<\/h1>[\s\S]*?New workflow/.exec(html)?.[0] ?? ''
    expect(head, 'the h1 and the button are in one head row').toContain('<h1')
    expect(html).not.toMatch(/<h2[^>]*>All workflows/)
    expect(html).toContain('aria-label="All workflows"')
    expect(html).toContain('aria-label="Workflows"')
  })

  it('is not drawn for an Approver who is not an Operator, who sets nothing up', () => {
    expect(mainOf(render({ me: BOB }))).not.toContain('New workflow')
  })
})

describe('Workflows has no Needs you (ADR 0066, point 5)', () => {
  const HOME = aliceHome as HomeOut

  /** Every kind of need at once: Alice's stop, connections, addresses and reply, Bob's approval and confirmations, a question and a declined test run. */
  const EVERY_KIND: HomeOut = {
    ...HOME,
    approvals: (bobHome as HomeOut).approvals,
    approvals_total: (bobHome as HomeOut).approvals_total,
    confirmations: (bobHome as HomeOut).confirmations,
    questions_for_me: (questionHome as HomeOut).questions_for_me,
    questions_for_me_total: (questionHome as HomeOut).questions_for_me_total,
    declined: (declinedHome as HomeOut).declined,
    declined_total: (declinedHome as HomeOut).declined_total,
  }
  const rowsOfNeeds = (html: string) =>
    Object.fromEntries(
      [...mainOf(html).matchAll(/<li data-home-item="([^"]+)" data-kind="([^"]+)" data-tone="([^"]+)">([\s\S]*?)<\/li>/g)].map((m) => [m[1] ?? '', { kind: m[2] ?? '', tone: m[3] ?? '', words: text(m[4] ?? '') }]),
    )

  it('has no Needs you section, no Do now or Set up, and no row of any kind of need, however much needs the person', () => {
    const html = mainOf(render({ me: BOB, home: EVERY_KIND }))
    expect(html).not.toContain('>Needs you</h2>')
    expect(html).not.toContain('data-home-item=')
    expect(text(html)).not.toMatch(/Do now|Set up/)
    expect(mainOf(render({ home: HOME }))).not.toContain('>Needs you</h2>')
  })

  it('has no count of Needs you anywhere: not in the Workflows rail item, not in its heading', () => {
    const html = render({ home: HOME })
    expect(navNames(html).filter((name) => name.startsWith('Workflows')), 'its rail item carries no number').toEqual([])
    expect(navNames(html).filter((name) => name.startsWith('Home'))).toEqual([`Home, ${String(needsTotal(HOME))} things need you`])
    expect(/<h1\b[^>]*>([\s\S]*?)<\/h1>/.exec(html)?.[1]).toBe('Workflows')
  })

  it('has Needs you only on Home, every kind of need in its words and tone, once each', () => {
    const onWorkflows = rowsOfNeeds(render({ me: BOB, home: EVERY_KIND }))
    const onHome = rowsOfNeeds(render({ me: BOB, home: EVERY_KIND, path: '/' }))
    expect(onWorkflows).toEqual({})
    expect(new Set(Object.values(onHome).map((row) => row.kind))).toEqual(new Set(['stopped', 'approval', 'connection', 'address', 'confirmation', 'declined', 'question', 'reply']))
    expect(Object.keys(onHome)).toHaveLength(needsTotal(EVERY_KIND))
    const words = Object.values(onHome).map((row) => row.words)
    expect(words).toEqual(expect.arrayContaining(['Jira isn’t answering', 'GitHub key expires Wed 18 Nov', 'FastAPI moved to fastapi/fastapi on GitHub', 'Dave waits to be confirmed as an Approver', 'LangServe can’t be found on GitHub']))
  })

  it('lists on Home the rows the strip counts, so the strip’s “N more” plus its one row is the number of rows there', () => {
    const html = mainOf(render({ home: HOME, drafts: draftsFixture.drafts, path: '/' }))
    expect([...html.matchAll(/data-home-item="/g)]).toHaveLength((pinnedOf(HOME)?.more ?? -1) + 1)
  })
})

const REPLY: ReplyView = { replied_by: 'bob', replied_by_name: 'Bob', replied_at: '2026-11-04T08:30:00Z', text: 'Looking into it.', status: 'answered' }
const REQUEST: TeamRequestView = {
  request_id: 'trq_01JD5RP',
  kind: 'support',
  about: { run_id: 'run_01JB9' },
  note: 'It stopped again.',
  asked_by: 'alice',
  asked_by_name: 'Alice',
  asked_at: '2026-11-04T07:02:00Z',
  status: 'answered',
  replies: [REPLY],
  posted_to_teams: true,
  not_posted_because: null,
}
const sectionOf = (html: string, name: string) => new RegExp(`<section[^>]*data-section="${name}"[\\s\\S]*?</section>`).exec(html)?.[0] ?? ''

describe('the rest of the page under Needs you', () => {
  const HOME = aliceHome as HomeOut
  const DRAFTS = draftsFixture.drafts as DraftView[]

  it('come in order: All workflows, Following up', () => {
    const html = mainOf(render({ home: HOME, drafts: DRAFTS }))
    const at = ['aria-label="All workflows"', 'data-workflow-id="', 'data-section="following"'].map((marker) => html.indexOf(marker))
    expect(at.every((index) => index >= 0)).toBe(true)
    expect(at).toEqual([...at].sort((a, b) => a - b))
  })

  it('has no Waiting on others, because a waiting workflow reads Needs you, or On with who it waits for, in its row', () => {
    expect(mainOf(render({ home: HOME }))).not.toContain('Waiting on others')
  })

  it('I5: lists no Planner card that is not set up, so its rows are the workflows the rail counts', () => {
    const one = { ...HOME, workflows: 1 }
    const html = mainOf(render({ home: one, useCases: [LANGGRAPH], drafts: DRAFTS }))
    expect(DRAFTS.length, 'the fixture has saved cards to leave out').toBeGreaterThan(0)
    expect(html).not.toContain('data-draft=')
    expect(html).not.toContain('?draft=')
    expect([...html.matchAll(/<li[^>]*data-workflow-id="/g)], 'one row, as the rail’s count of 1').toHaveLength(one.workflows)
  })

  it('I5: shows Nothing here yet when the only unfinished things are Planner cards, which stay in the Home chat', () => {
    const html = mainOf(render({ home: HOME, useCases: [], drafts: DRAFTS }))
    expect(text(html)).toContain('Nothing here yet')
    expect(html).not.toContain('data-draft=')
  })

  it('lists a drafted workflow not set up yet as a row whose one link opens its card in the chat, with the card’s own pill and where it stands', () => {
    const unsent: DraftedItemView = { drafted_id: 'dw_01', use_case_id: 'uc_dw01', name: 'Weekly LangGraph releases to Teams', state: 'draft', in_n8n: false, saved_at: '2026-11-04T06:24:00Z', sent_at: null }
    const sent: DraftedItemView = { ...unsent, drafted_id: 'dw_02', use_case_id: 'uc_dw02', name: 'Morning Hacker News digest', state: 'waiting', sent_at: '2026-11-04T06:30:00Z' }
    const declined: DraftedItemView = { ...unsent, drafted_id: 'dw_03', use_case_id: 'uc_dw03', name: 'Weekly closed tickets digest', state: 'declined', declined_by: 'Bob', reason: 'Not needed' }
    const open: DraftedItemView = { ...unsent, drafted_id: 'dw_04', use_case_id: 'uc_dw04', name: 'Patch notes digest', in_n8n: true }
    const html = mainOf(render({ home: HOME, drafted: [unsent, sent, declined, open] }))
    const row = (id: string) => new RegExp(`<li[^>]*data-drafted="${id}"[\\s\\S]*?</li>`).exec(html)?.[0] ?? ''
    expect(text(row('dw_01'))).toBe('Weekly LangGraph releases to Teams Last saved Today, 14:24. Draft')
    expect(row('dw_01')).toMatch(/<a[^>]*href="\/\?drafted=dw_01"/)
    expect(row('dw_01')).not.toContain('<button')
    expect(text(row('dw_02'))).toBe('Morning Hacker News digest Sent for approval Today, 14:30. Waiting for approval')
    expect(text(row('dw_03')), 'a declined draft is still a Draft (W16h A2)').toBe('Weekly closed tickets digest Bob declined it: Not needed. Draft')
    expect(text(row('dw_04'))).toBe('Patch notes digest Open for editing in n8n. Last saved Today, 14:24. Draft')
    expect(html.indexOf('data-drafted=')).toBeGreaterThan(html.indexOf('aria-label="Workflows"'))
  })

  it('shows a drafted workflow instead of Nothing here yet when it is the only one', () => {
    const only: DraftedItemView = { drafted_id: 'dw_01', use_case_id: 'uc_dw01', name: null, state: 'drafting', in_n8n: false, saved_at: '2026-11-04T06:24:00Z', sent_at: null }
    const html = mainOf(render({ home: HOME, useCases: [], drafted: [only] }))
    expect(text(html)).not.toContain('Nothing here yet')
    expect(html).toContain('data-drafted="dw_01"')
  })

  it('shows an Approver a draft waiting for their approval, in Home’s words, and leads to the approval (walk Z1, W3)', () => {
    const waiting: DraftedItemView = { drafted_id: 'dw_02', use_case_id: 'uc_dw02', name: 'Post open Jira bugs weekly', state: 'waiting', in_n8n: false, saved_at: '2026-11-04T06:24:00Z', sent_at: '2026-11-04T06:30:00Z', approval_to_decide: 'apr_01' }
    const html = mainOf(render({ me: BOB, home: bobHome as HomeOut, drafted: [waiting] }))
    const row = new RegExp('<li[^>]*data-drafted="dw_02"[\\s\\S]*?</li>').exec(html)?.[0] ?? ''
    expect(text(row)).toBe('Post open Jira bugs weekly Needs your approval to go live. Waiting for approval')
    expect(row).toMatch(/<a[^>]*href="\/deploy-approvals\/apr_01"/)
  })

  it('shows no Planner card to an Approver who is not an Operator either', () => {
    expect(render({ me: BOB, home: bobHome as HomeOut, drafts: DRAFTS })).not.toContain('data-draft=')
  })

  it('lists the person’s requests under Following up with the status and the latest reply, each opening that request', () => {
    const following = sectionOf(mainOf(render({ home: HOME })), 'following')
    expect(text(following)).toContain('It stopped again. Platform problem')
    expect(text(following)).toContain('Answered by Bob: Looking into it.')
    expect(following).toContain('href="/workflows?request=trq_01JD5RP"')
  })

  it('says how many requests Following up shows of how many, with Show more for the rest, and nothing of the kind when all show', () => {
    const many: HomeOut = { ...HOME, following_up_total: 63, following_up_next: 'next-page' }
    const following = sectionOf(mainOf(render({ home: many })), 'following')
    expect(following).toMatch(/role="status"[^>]*>Showing 1 of 63\.<\/p>/)
    expect(following).toMatch(/<button type="button"[^>]*>Show more<\/button>/)
    const all = sectionOf(mainOf(render({ home: HOME })), 'following')
    expect(text(all)).not.toContain('Showing')
    expect(all).not.toContain('Show more')
  })

  it('shows a reply the person has not opened in Needs you on Home, and under Following up here', () => {
    const home = mainOf(render({ home: HOME, path: '/' }))
    expect(home).toContain('data-home-item="reply:trq_01JD5RP"')
    expect(text(home)).toContain('Bob replied to your report')
    expect(home).toMatch(/<li[^>]*data-home-item="reply:trq_01JD5RP"[^>]*><a[^>]*href="\/workflows\?request=trq_01JD5RP"/)
    const html = mainOf(render({ home: HOME }))
    expect(html).not.toContain('data-home-item=')
    expect(html).toContain('data-request="trq_01JD5RP"')
  })

  it('leaves a request in Following up but not in Needs you on Home once the person has opened it', () => {
    const opened: HomeOut = { ...HOME, replied: [] }
    const html = mainOf(render({ home: opened }))
    expect(mainOf(render({ home: opened, path: '/' }))).not.toContain('reply:trq_01JD5RP')
    expect(html).toContain('data-request="trq_01JD5RP"')
  })
})

describe('Team requests, for whoever may answer them', () => {
  const DONE: TeamRequestView = { ...REQUEST, request_id: 'trq_done', status: 'done', note: 'Closed one.' }
  const CAROLS: TeamRequestView = { ...REQUEST, request_id: 'trq_carol', asked_by: 'carol', asked_by_name: 'Carol', note: 'Carol asks.', status: 'open', replies: [] }

  it('lists other people’s requests that are not done, each a link to the request', () => {
    const section = sectionOf(mainOf(render({ me: BOB, home: aliceHome as HomeOut, teamRequests: [REQUEST, DONE, CAROLS] })), 'team-requests')
    expect(section).toMatch(/<h2[^>]*>Team requests<span[^>]*>2<\/span><\/h2>/)
    expect(section).toContain('href="/workflows?request=trq_01JD5RP"')
    expect(section).toContain('href="/workflows?request=trq_carol"')
    expect(section).not.toContain('trq_done')
    expect(text(section)).toContain('Carol asks.')
    expect(text(section)).toContain('Carol ·')
  })

  it('leaves out the person’s own requests, which Following up already shows', () => {
    const section = sectionOf(mainOf(render({ me: ALICE, home: aliceHome as HomeOut, teamRequests: [REQUEST, CAROLS] })), 'team-requests')
    expect(section).not.toContain('trq_01JD5RP')
    expect(section).toContain('trq_carol')
  })

  it('offers a retry instead of hiding the inbox on a failed read', () => {
    const section = sectionOf(mainOf(render({ me: BOB, teamRequests: new Error('offline') })), 'team-requests')
    expect(section).toContain('Couldn’t load team requests.')
    expect(section).toContain('Try again')
  })

  it('draws nothing when no request waits on the team', () => {
    expect(mainOf(render({ me: BOB, home: aliceHome as HomeOut, teamRequests: [DONE] }))).not.toContain('data-section="team-requests"')
  })
})

describe('a request opened by its link', () => {
  const open = (setup: Setup) => mainOf(render({ home: aliceHome as HomeOut, ...setup, request: { id: 'trq_01JD5RP', ...setup.request } }))

  it('shows the request, who asked, the replies and a reply form to anyone on the team', () => {
    for (const me of [BOB, CAROL]) {
      const html = open({ me, request: { id: 'trq_01JD5RP', data: REQUEST } })
      expect(text(html)).toContain('Alice reported a platform problem')
      expect(text(html)).toContain('It stopped again.')
      expect(text(html)).toContain('Bob')
      expect(text(html)).toContain('Looking into it.')
      expect(html).toContain('href="/runs/run_01JB9"')
      expect(html).toMatch(/<label[^>]*>Your reply<\/label>/)
      expect(html).toMatch(/<button[^>]*>Send reply<\/button>/)
    }
  })

  it('offers someone else Answered, and Done for when nothing more will happen', () => {
    const html = open({ me: BOB, request: { id: 'trq_01JD5RP', data: REQUEST } })
    expect(html).toMatch(/<input[^>]*type="radio"[^>]*checked=""[^>]*\/>Answered/)
    expect(text(html)).toContain('Done, nothing more will happen')
  })

  it('speaks to the asker as you, and offers them only Add and Mark done', () => {
    const html = open({ me: ALICE, request: { id: 'trq_01JD5RP', data: REQUEST } })
    expect(text(html)).toContain('You reported a platform problem')
    expect(text(html)).not.toContain('Alice reported')
    expect(text(html)).toContain('Add to your request')
    expect(html).toMatch(/<button[^>]*>Add<\/button>/)
    expect(html).toMatch(/<button[^>]*>Mark done<\/button>/)
    expect(html).not.toContain('type="radio"')
    expect(html).not.toContain('Send reply')
  })

  it('offers the asker no second Mark done once the request is done, and says a note keeps it done', () => {
    const closed: TeamRequestView = { ...REQUEST, status: 'done' }
    const html = open({ me: ALICE, request: { id: 'trq_01JD5RP', data: closed } })
    expect(html).toMatch(/<button[^>]*>Add<\/button>/)
    expect(html).not.toContain('Mark done')
    expect(text(html)).toContain('This request is done. A note adds to it and keeps it done.')
  })

  it('shows an Approver no note about changing workflows on a request, which is not the list', () => {
    expect(text(open({ me: BOB, request: { id: 'trq_01JD5RP', data: REQUEST } }))).not.toContain('Only Operators change')
  })

  it('labels the asker’s own note as an addition, never as an answer', () => {
    const noted: TeamRequestView = { ...REQUEST, status: 'open', replies: [{ ...REQUEST.replies[0]!, replied_by: 'alice', replied_by_name: 'Alice', status: 'added' }] }
    const html = open({ me: BOB, request: { id: 'trq_01JD5RP', data: noted } })
    expect(text(html)).toContain('Added to the request')
    expect(text(html)).not.toMatch(/· Answered/)
  })

  it('replaces the list while it is open, and leaves the way back to the header', () => {
    const html = open({ request: { id: 'trq_01JD5RP', data: REQUEST } })
    expect(html).not.toContain('aria-label="Workflows"')
    expect(html).not.toContain('aria-label="Needs you"')
    expect(html).not.toMatch(/<a[^>]*href="\/workflows"[^>]*>[\s\S]*Workflows<\/a>/)
  })

  it('says plainly when the id is unknown, without a Try again', () => {
    const html = open({ request: { id: 'trq_01JD5RP', data: new ApiError(404, null) } })
    expect(text(html)).toContain('There is no request with that link')
    expect(html).not.toContain('Try again')
  })

  it('offers Try again when the platform did not answer', () => {
    const html = open({ request: { id: 'trq_01JD5RP', data: new ApiError(503, null) } })
    expect(text(html)).toContain('The request could not be loaded')
    expect(html).toContain('Try again')
  })

  it('says when the card did not reach Teams, and when nobody has replied', () => {
    const html = open({ request: { id: 'trq_01JD5RP', data: { ...REQUEST, replies: [], status: 'open', posted_to_teams: false, not_posted_because: 'no_channel' } } })
    expect(text(html)).toContain('Nobody has replied yet.')
    expect(text(html)).toContain('No Teams channel is set up')
  })

  it('has nothing on it that approves', () => {
    const html = open({ request: { id: 'trq_01JD5RP', data: REQUEST } })
    expect(html).not.toMatch(/Approve|Decline|Review and decide/)
  })
})

describe('the sandbox is not started from Workflows (ADR 0066, point 5)', () => {
  it('has no Build it in the sandbox, for anyone, even a person with n8n access', () => {
    for (const me of [{ ...CAROL, n8n_access: true }, CAROL, BOB, { ...BOB, n8n_access: true }]) {
      const html = render({ me })
      expect(html).not.toContain('data-section="build-in-sandbox"')
      expect(text(html)).not.toMatch(/Build it in the sandbox|sandbox/i)
    }
  })
})

/** Desktop review F15: a list that couldn't be read never looks like an empty one. */
describe('Workflows when part of the list can’t be read', () => {
  it('says the drafted workflows are missing and offers Try again', () => {
    const said = text(mainOf(render({ drafted: new ApiError(503, null) })))
    expect(said).toContain(DRAFTS_UNREAD)
    expect(said).toContain('Try again')
    expect(said).toContain('Morning bug report check')
  })

  it('keeps the list it read last, says so and offers Try again', () => {
    const said = text(mainOf(render({ stale: true, drafted: [] })))
    expect(said).toContain(LIST_STALE)
    expect(said).toContain('Morning bug report check')
  })

  it('says nothing more when every read worked', () => {
    const said = text(mainOf(render({ drafted: [] })))
    expect(said).not.toContain(DRAFTS_UNREAD)
    expect(said).not.toContain(LIST_STALE)
  })
})

/** Desktop review F24: search and filter are in the address, so Back from a workflow finds the list as it was left. */
describe('Workflows’ search in the address', () => {
  it('draws the search and filter the address names', () => {
    const html = mainOf(render({ drafted: [], search: '?q=bug' }))
    expect(html).toMatch(/<input[^>]*id="find-workflows"[^>]*value="bug"/)
    expect(text(html)).toContain('Morning bug report check')
    expect(text(html)).not.toContain(WATCHLIST.name)
  })

  it('reads an unknown filter as All', () => {
    expect(filterFrom('nonsense')).toBe('all')
    expect(filterFrom('paused')).toBe('paused')
    expect(filterFrom(null)).toBe('all')
  })
})
