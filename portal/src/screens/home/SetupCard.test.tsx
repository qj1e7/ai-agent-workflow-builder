import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import created from '../../../../contracts/fixtures/builder/agent-use-case.off.created.json'
import draftUseCase from '../../../../contracts/fixtures/builder/use-case.draft.json'
import approvalOff from '../../../../contracts/fixtures/builder/planner-deploy.approval-off.json'
import readsOnly from '../../../../contracts/fixtures/builder/planner-deploy.reads-only.json'
import declined from '../../../../contracts/fixtures/builder/planner-deploy.declined.json'
import deploying from '../../../../contracts/fixtures/builder/planner-deploy.deploying.json'
import deployedApprovalOff from '../../../../contracts/fixtures/builder/planner-deploy.on-approval-off.json'
import deployed from '../../../../contracts/fixtures/builder/planner-deploy.on.json'
import plannerChecks from '../../../../contracts/fixtures/builder/planner-deploy.checks.json'
import githubPlaces from '../../../../contracts/fixtures/builder/place-choices.github_repo.json'
import pagePlaces from '../../../../contracts/fixtures/builder/place-choices.confluence_page.json'
import ready from '../../../../contracts/fixtures/builder/planner-deploy.ready.json'
import testFailed from '../../../../contracts/fixtures/builder/planner-deploy.test-failed.json'
import waiting from '../../../../contracts/fixtures/builder/planner-deploy.waiting.json'
import setupCard from '../../../../contracts/fixtures/planner/answer.setup_card.json'
import setupCross from '../../../../contracts/fixtures/planner/answer.setup_card.cross.json'
import simulated from '../../../../contracts/fixtures/builder/drafted.simulated.json'
import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import { plannerDeployKey } from '../../api/draftedQueries'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import planUseOne from '../../../../contracts/fixtures/cards/plan.use-one.json'
import statuses from '../../../../contracts/fixtures/watchlist/statuses.json'
import type { FindOut, DraftedWorkflowView, PlaceChoicesOut, Me, PlanOut, PlannerDeployView, SetupCardReply, SimulationView, UseCaseCreated, UseCaseSimulationView, UseCaseView, WatchlistView } from '../../api/types'
import type { Made, SetUp } from '../../api/workflowQueries'
import { Building } from './Building'
import { BuildPanel } from './BuildPanel'
import { afterPartCheck, cardFrom, changeRow, planView, removeStep, STEP_REMOVED, taskWithoutSchedule } from './card'
import { PartsList } from './PartsList'
import { CardMemoryContext, newCardMemory, type CardKept } from './cardMemory'
import { sayOf } from './answers'
import { frozenParts, SetupCard, type CardStart } from './SetupCard'
import { CardLive } from './primary'

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator'] }
const CREATED = created as UseCaseCreated
const DRAFT = draftUseCase as UseCaseView
const ON: UseCaseView = { ...DRAFT, state: 'on', next_run_at: '2026-11-16T00:00:00Z' }
const SETUP = { ...(setupCard as SetupCardReply), similar: null }
const TYPED = 'Every Friday, sum up the tickets we closed this week'

const session = createDevSession({ getItem: () => ALICE.id, setItem: () => undefined })
const scope = session.cacheScope()

interface World {
  readonly useCase?: UseCaseView
  /** Where Deploy to live stands, as GET /api/v1/use-cases/{id}/deploy answers it. Unread when absent. */
  readonly planner?: PlannerDeployView
  /** The workflow's read failed. */
  readonly unread?: boolean
  readonly watched?: WatchlistView
  readonly made?: { readonly key: string; readonly made: Made }
  readonly setUp?: SetUp | null
  readonly kept?: CardKept
  /** The workflow's version tried on practice systems, as GET /api/v1/use-cases/{id}/simulation answers it. */
  readonly simulation?: UseCaseSimulationView
  /** The Jira projects the platform may use, as GET /api/v1/tools lists them. */
  readonly projects?: readonly string[]
  /** The tools the platform lists, with what each does, so the card knows which of a plan's steps write. */
  readonly tools?: readonly { id: string; kind: 'read' | 'write' }[]
  /** What the software finder answered for a name, as POST /api/v1/watchlist/find gives it. */
  readonly found?: { readonly name: string; readonly answer: FindOut }
  /** The finder's call failed, as the platform or the network answered it. */
  readonly findFailed?: { readonly name: string; readonly error: Error }
  /** What the key can reach, as GET /api/v1/place-choices/{kind} answers it. */
  readonly places?: PlaceChoicesOut
  /** Who is signed in. Alice, an Operator, unless a test says otherwise. */
  readonly who?: Me
}

const HELD: SetUp = { created: CREATED, at: Date.now() - 60_000 }

function render(node: ReactNode, { useCase = DRAFT, setUp = HELD, kept, unread = false, watched, made, planner, simulation, projects, tools, found, findFailed, places, who = ALICE }: World = {}): string {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', scope], who)
  if (planner) queryClient.setQueryData(plannerDeployKey(scope, planner.use_case_id), planner)
  if (unread) queryClient.getQueryCache().build(queryClient, { queryKey: keys.useCase(scope, useCase.use_case_id) }).setState({ status: 'error', error: new Error('no answer'), fetchStatus: 'idle' })
  else queryClient.setQueryData(keys.useCase(scope, useCase.use_case_id), useCase)
  if (setUp) queryClient.setQueryData(keys.setUp(scope, CREATED.use_case_id), setUp)
  if (watched) queryClient.setQueryData(keys.watchlist(scope), watched)
  if (projects || tools) queryClient.setQueryData(keys.tools(), { tools: tools ?? [], jira_projects: projects ?? [] })
  if (found) queryClient.setQueryData(keys.softwareFind(scope, found.name), found.answer)
  if (findFailed) queryClient.getQueryCache().build(queryClient, { queryKey: keys.softwareFind(scope, findFailed.name) }).setState({ status: 'error', error: findFailed.error, fetchStatus: 'idle' })
  if (places) queryClient.setQueryData(keys.placeChoices(scope, places.kind), places)
  if (made) queryClient.setQueryData(keys.made(scope, made.key), made.made)
  if (simulation) queryClient.setQueryData(keys.useCaseSimulation(scope, simulation.use_case_id), simulation)
  const memory = newCardMemory()
  if (kept) memory.keep(kept)
  if (kept?.draft) memory.save.set({ kind: 'saved' })
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <CardMemoryContext.Provider value={memory}>{node}</CardMemoryContext.Provider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const card = (reply: SetupCardReply, typed = TYPED) => <SetupCard start={{ form: cardFrom(reply.name, reply.rows, typed, reply.parts), plan: null, draftId: null, similar: reply.similar }} />
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replaceAll('&amp;', '&').replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? ''))
const pill = (html: string) => text(/<span[^>]*data-draft-pill[^>]*>([\s\S]*?)<\/span>/.exec(html)?.[1] ?? '')

const view = (fixture: unknown) => fixture as PlannerDeployView
const READY = view(ready)

function building(world: World = {}): string {
  return render(<Building useCaseId={CREATED.use_case_id} title="LangGraph release check" parts={[{ key: 'When', mark: 'ok', label: 'When', body: 'Every Monday at 8:00' }]} newAgents={[]} draftKept={false} />, { planner: READY, ...world })
}

describe('release checks before a project is chosen', () => {
  const release: SetupCardReply = {
    ...SETUP, name: 'LangGraph release check', parts: [],
    rows: [
      { kind: 'schedule', text: 'Every weekday at 9', state: 'understood', note: null },
      { kind: 'look_for', text: 'New releases of langchain-ai/langgraph', state: 'understood', note: null },
      { kind: 'do', text: 'Create 1 Jira ticket', state: 'changed', note: 'I filled this in.' },
      { kind: 'where', text: '', state: 'missing', note: null },
    ],
  }
  const watched = statuses as WatchlistView

  it('checks for an existing watch by repository and asks about Jira before asking for a project or time', () => {
    const html = render(card(release), { watched, projects: ['MOCK'] })
    expect(text(html)).toContain('Your watchlist already checks LangGraph every Monday at 9:00')
    expect(html).toContain('/software/sw_01JBW00000000000000000002')
    expect(buttons(html)).toContain('Continue with Jira')
    expect(buttons(html)).toContain('No ticket')
    expect(text(html)).not.toMatch(/which project|9:00 or 21:00|Set it up|Pick the/)
    expect(sayOf(release)).toContain('Jira')
  })

  it('distinguishes a paused watch from an active schedule and ignores a repository with the same display name', () => {
    const paused = text(render(card(release), { watched: { ...watched, state: 'paused' } }))
    expect(paused).toContain('paused')
    expect(paused).not.toContain('already checks')
    const other = { ...watched, software: watched.software.map(row => ({ ...row, source: { ...row.source, ref: 'other/langgraph' } })) }
    expect(text(render(card(release), { watched: other }))).not.toContain('View existing check')
  })

  it('keeps a ticket the person actually requested on the normal setup path', () => {
    const explicit = { ...release, rows: release.rows.map(r => r.kind === 'do' ? { ...r, state: 'understood' as const } : r) }
    expect(text(render(card(explicit), { watched }))).toContain('9:00 or 21:00')
    expect(text(render(card(explicit), { watched }))).not.toContain('Continue with Jira')
  })
})

describe('the set-up card before Set up', () => {
  it('draws its pill through the one Pill, so it has the sketch’s tint and icon and not plain text', () => {
    expect(render(card(SETUP))).toMatch(/<span class="[^"]*pill[^"]*"[^>]*data-draft-pill[^>]*data-tone="quiet"/)
  })

  it('is a Draft that asks every open question in its own row and says Pick 1 more to finish in place of the main button', () => {
    const html = render(card(SETUP))
    expect(pill(html)).toBe('Draft')
    expect(html.match(/data-mark="ask"/g)).toHaveLength(1)
    expect(text(html)).toContain('Pick 1 more to finish')
    expect(buttons(html)).not.toContain('Set it up')
    expect(buttons(html).slice(-1)).toEqual(['Never mind'])
    expect(html, 'no button is shown dead').not.toMatch(/<button[^>]*disabled/)
  })

  it('marks a part the Planner filled in as I guessed, next to its Change', () => {
    const form = cardFrom(SETUP.name, SETUP.rows, TYPED, SETUP.parts)
    const guessed = { ...form, rows: form.rows.map((row) => (row.kind === 'look_for' ? { ...row, state: 'changed' as const, note: 'I picked the closed ones.' } : row)) }
    const html = render(<SetupCard start={{ form: guessed, plan: null, draftId: null, similar: null }} />)
    expect(text(html)).toContain('I guessed')
  })

  it('names the parts Watch, When and Then, in that order, and crosses each part it can’t do', () => {
    const html = render(card(setupCross as SetupCardReply, 'Every Friday at 5pm, sum up the tickets we closed this week in MOCK and colour them by team'))
    const keys = [...html.matchAll(/data-part="([^"]+)"/g)].map((m) => m[1])
    expect(keys).toEqual(['Watch', 'When', 'Then', 'cross-0'])
    expect(text(html)).toContain('Can’t do: “colour them by team” I didn’t follow this part.')
    expect(buttons(html)).toContain('Set it up')
  })

  it('keeps a card the Planner offered instead as a draft only once they changed something on it', () => {
    const form = cardFrom(SETUP.name, SETUP.rows, TYPED, SETUP.parts)
    const offered = (
      <CardLive.Provider value={false}>
        <SetupCard start={{ form, plan: null, draftId: null, similar: null, offered: true }} />
      </CardLive.Provider>
    )
    expect(text(render(offered))).toBe('You didn’t pick this, so it wasn’t saved.')
    const picked: CardKept = { form, draft: 'drf-1', phase: { kind: 'open' }, keeping: 'keeps' }
    expect(text(render(offered, { kept: picked }))).toBe('Saved as a draft. Open it from Saved drafts on Home to carry on.')
  })

  it('keeps nothing once Build it with any n8n block handed its request to the drafter, whatever it was', () => {
    const form = cardFrom(SETUP.name, SETUP.rows, TYPED, SETUP.parts)
    const replaced = (offered: boolean) => (
      <CardLive.Provider value={false}>
        <SetupCard start={{ form, plan: null, draftId: null, similar: null, offered }} />
      </CardLive.Provider>
    )
    const handedOver: CardKept = { form, draft: null, phase: { kind: 'open' }, keeping: 'handed_over' }
    for (const offered of [false, true]) expect(text(render(replaced(offered), { kept: handedOver }))).toBe('Building it with any n8n block instead, so this card isn’t saved.')
  })

  it('is Dropped after Never mind, saying nothing was set up, with no button', () => {
    const html = render(card(SETUP), { kept: { form: cardFrom(SETUP.name, SETUP.rows, TYPED, SETUP.parts), draft: null, phase: { kind: 'dropped' }, keeping: 'keeps' } })
    expect(pill(html)).toBe('Dropped')
    expect(text(html)).toContain('Nothing was set up.')
    expect(buttons(html)).toEqual([])
  })

  it('settles a card drawn again while it was being set up: built from what Set up made, or open with why it was refused', () => {
    const form = cardFrom(SETUP.name, SETUP.rows, TYPED, SETUP.parts)
    const built = render(card(SETUP), { kept: { form, draft: null, phase: { kind: 'creating', key: 'press_1' }, keeping: 'keeps' }, made: { key: 'press_1', made: { kind: 'built', useCaseId: CREATED.use_case_id, draftKept: false, newAgents: [] } } })
    expect(pill(built)).not.toBe('Draft')
    expect(text(built)).not.toContain('Starting…')
    const refused = render(card(SETUP), { kept: { form, draft: null, phase: { kind: 'creating', key: 'press_2' }, keeping: 'keeps' }, made: { key: 'press_2', made: { kind: 'refused', said: ['Give the workflow a name.'] } } })
    expect(pill(refused)).toBe('Draft')
    expect(text(refused)).toContain('Give the workflow a name.')
    expect(text(refused)).toMatch(/Pick \d more to finish/)
  })

  it('keeps their own words quoted for a clause it didn’t follow, as the sketch does', () => {
    const html = render(card(setupCross as SetupCardReply, 'Every Friday at 5pm, sum up the tickets we closed this week in MOCK and colour them by team'))
    expect(text(html)).toContain('Can’t do: “colour them by team” I didn’t follow this part.')
  })

  it('leads with the workflow they already have when the name matches one', () => {
    const html = render(card(setupCard as SetupCardReply), { useCase: { ...ON, use_case_id: 'uc_01JB8', name: 'Weekly summary of closed tickets', schedule: { ...DRAFT.schedule!, day: 'friday', at: '17:00' } } })
    expect(text(html)).toContain('It already watches langchain-ai/langgraph, every Friday at 17:00.')
    expect(buttons(html)).toEqual(['Set up another', 'Open it'])
  })
})

describe('the Jira step of the set-up card', () => {
  const TICKET = 'Check LangGraph on GitHub for new releases every weekday at 9am, and create a Jira ticket when there’s a new one.'
  const ROWS: SetupCardReply['rows'] = [
    { kind: 'schedule', text: 'Every weekday at 9am', state: 'understood', note: null },
    { kind: 'look_for', text: 'New releases of langchain-ai/langgraph', state: 'understood', note: null },
    { kind: 'do', text: 'Create a Jira ticket for each new one', state: 'understood', note: null },
    { kind: 'where', text: '', state: 'missing', note: null },
  ]
  const reply: SetupCardReply = { ...SETUP, rows: ROWS, parts: [] }
  const TICKET_PLAN = {
    decision: 'use_one',
    agents: [
      {
        card: {
          card_id: 'crd_tickets',
          name: 'Ticket maker',
          inputs: [{ name: 'Jira project', kind: 'jira_project', what: 'The Jira project that gets the ticket.', example: 'MOCK' }],
          blocks: [{ say: 'Create a ticket.', tool: 'jira.create_ticket' }],
        },
        values: {},
        part: '',
        missing: [],
      },
    ],
    reason: '',
    questions: [],
  } as unknown as PlanOut
  /** The card once the Planner's plan has loaded, which is what says a ticket is written. */
  const planned = (r: SetupCardReply, typed: string) => {
    const form = cardFrom(r.name, r.rows, typed, r.parts)
    return <SetupCard start={{ form, plan: { task: taskWithoutSchedule(form.rows), answer: TICKET_PLAN }, draftId: null, similar: null }} />
  }
  const partText = (html: string, key: string) =>
    text(
      (html.split(`data-part="${key}"`)[1] ?? '')
        .split('data-part=')[0]
        ?.replace(/^[^>]*>/, '')
        .replace(/<[^>]*$/, '') ?? '',
    )

  it('keeps a weekly time visible while asking only for the day', () => {
    const form = cardFrom('Bug list', [
      { kind: 'schedule', text: 'Weekly at 9 am Singapore time', state: 'understood', note: null },
      ...ROWS.slice(1),
    ], 'Weekly at 9 am Singapore time')
    const start = { form, plan: null, draftId: null, similar: null }
    const when = partText(render(<SetupCard start={start} />), 'When')
    expect(when).toContain('Every week at 9:00, Singapore time')
    expect(when).toContain('Which day?')
    expect(when).not.toContain('How often?')
    expect(when).not.toContain('At what time?')
  })

  it('keeps the day, but leaves the time and zone open when two times clash', () => {
    const form = cardFrom('Bug list', [
      { kind: 'schedule', text: '', state: 'missing', note: null },
      ...ROWS.slice(1),
    ], 'Every Friday at 9am and 5pm list open tickets', [
      { text: '9am and 5pm', mark: 'cant', reason: 'one_time', note: null, choices: ['9am', '5pm'] },
    ])
    const start = { form, plan: null, draftId: null, similar: null }
    const when = partText(render(<SetupCard start={start} />), 'When')
    expect(when).toContain('Every Friday')
    expect(when).toContain('9:00 or 17:00?')
    expect(when).not.toContain('Singapore time')
  })

  it('asks which project in the Then row, with the platform’s projects as buttons and a link to type another', () => {
    const html = render(planned(reply, TICKET), { projects: ['MOCK'] })
    const then = partText(html, 'Then')
    expect(then).toContain('Create 1 Jira ticket in which project?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['MOCK', 'Another project']))
    expect(html.match(/data-mark="ask"/g), 'the Then row is the one open part').toHaveLength(1)
    expect(then, 'no empty chip for where it goes').not.toContain('where it goes')
    expect(then).not.toContain('Where should the result go?')
    expect(html, 'no free-text box until Another project').not.toMatch(/<input[^>]*type="text"/)
    expect(text(html)).toContain('Pick 1 more to finish')
  })

  it('waits for the plan before it asks where the result goes: no empty chip and no question yet', () => {
    const html = render(card(reply, TICKET), { projects: ['MOCK'] })
    expect(partText(html, 'Then')).not.toContain('where it goes')
    expect(partText(html, 'Then')).not.toContain('Where should the result go?')
    expect(partText(html, 'Then')).not.toContain('in which project?')
    expect(text(html)).not.toContain('Each ticket needs')
  })

  it('explains the Portal approval and Teams notice once a ticket write is known', () => {
    const html = render(planned(reply, TICKET), { projects: ['MOCK'] })
    expect(text(html)).not.toContain('After a yes')
    expect(partText(html, 'Then')).toContain('Each ticket needs an Approver’s approval in the Portal, after a notice in Teams.')
  })

  describe('the Approval step row', () => {
    const open = (typed: Record<string, string> = {}) => {
      const form = cardFrom(reply.name, ROWS, TICKET, [])
      const kept: CardKept = { form: { ...form, typed: { ...form.typed, ...typed } }, draft: null, phase: { kind: 'open' }, keeping: 'keeps' }
      return render(<SetupCard start={{ form, plan: { task: taskWithoutSchedule(form.rows), answer: TICKET_PLAN }, draftId: null, similar: null }} />, { projects: ['MOCK'], kept })
    }
    const step = (html: string) => text(/<li[^>]*data-part="approval-step-0"[\s\S]*?<\/li>/.exec(html)?.[0] ?? '')

    it('shows the named day and the requested approval choice before a search is known', () => {
      const form = cardFrom('Recurring ticket in OPS', [
        { kind: 'schedule', text: 'Every Friday', state: 'understood', note: null },
        { kind: 'look_for', text: '', state: 'missing', note: null },
        { kind: 'do', text: 'Create 1 Jira ticket', state: 'understood', note: null },
        { kind: 'where', text: 'Jira project OPS', state: 'understood', note: null },
      ], 'Every Friday create a ticket in OPS, no need to ask anyone')
      const start = { form, plan: null, draftId: null, similar: null }
      const html = render(<SetupCard start={{ ...start, form: removeStep(form, true, true) }} />)
      expect(partText(html, 'When')).toContain('Every Friday')
      expect(partText(html, 'When')).toContain('Singapore time')
      expect(partText(html, 'When')).toContain('At what time?')
      expect(partText(html, 'Then')).toContain('without asking an Approver')
      expect(partText(html, 'Then')).toContain('going live')
      expect(buttons(html)).not.toContain('Set it up')
      expect(text(render(<SetupCard start={start} />))).not.toContain('without asking an Approver')
    })

    it('shows one row for the plan’s write, with what it does and Remove the step', () => {
      const html = open()
      expect(step(html)).toBe('Will do: Approval step Ask an Approver It waits for an Approver on each run, before each ticket is made. Remove the step')
      expect(buttons(html)).toContain('Remove the step')
      expect(partText(html, 'Then')).toContain('Each ticket needs an Approver’s approval in the Portal, after a notice in Teams.')
    })

    it('reads None, You removed it once removed, with Put it back and the risk note, and drops the Then line', () => {
      const html = open({ [STEP_REMOVED]: '1' })
      expect(step(html)).toContain('Risk note: Approval step None. You removed it, so nothing waits for an Approver on each run. Put it back')
      expect(text(html)).toContain('Risk note: Creates each ticket with no approval on each run Without “Ask an Approver”, nobody sees a ticket before it is made.')
      expect(buttons(html)).toContain('Put it back')
      expect(buttons(html)).not.toContain('Remove the step')
      expect(partText(html, 'Then')).not.toContain('Each ticket needs an Approver’s approval in the Portal, after a notice in Teams.')
    })

    it('keeps the removed approval step out of the first card while waiting for the plan', () => {
      const form = removeStep(cardFrom(reply.name, ROWS, TICKET, []), true)
      const html = render(<SetupCard start={{ form, plan: null, draftId: null, similar: null }} />, { projects: ['MOCK'] })
      expect(partText(html, 'Then')).not.toContain('Each ticket needs')
    })

    it('says the risk note with a mark of its own, never colour alone', () => {
      expect(open({ [STEP_REMOVED]: '1' })).toMatch(/data-mark="note"/)
      expect(open()).not.toMatch(/data-mark="note"/)
    })

    it('draws no row where the plan writes nothing', () => {
      const form = cardFrom(reply.name, ROWS, TICKET, [])
      const html = render(<SetupCard start={{ form, plan: { task: taskWithoutSchedule(form.rows), answer: TICKET_PLAN }, draftId: null, similar: null }} />, { projects: ['MOCK'], tools: [{ id: 'jira.create_ticket', kind: 'read' }] })
      expect(html).not.toContain('approval-step-0')
    })
  })

  it('keeps the same sentence once Set up is pressed', () => {
    const form = cardFrom(reply.name, ROWS, TICKET, [])
    const words = text(renderToStaticMarkup(<PartsList parts={frozenParts(form, null, null)} />))
    expect(words).toContain('Changes Create a Jira ticket for each new one')
    expect(words, 'who approves is the card’s Approves row, not a sentence under Changes').not.toContain('Each ticket needs an Approver’s approval')
    expect(words).not.toContain('After a yes')
  })

  it('asks every open part at once from the start: How often?, At what time? and the project, each with its buttons, and counts them', () => {
    const open: SetupCardReply = { ...reply, rows: ROWS.map((row) => (row.kind === 'schedule' ? { ...row, text: '', state: 'missing' as const } : row)) }
    const html = render(planned(open, 'Check LangGraph and create a Jira ticket'), { projects: ['MOCK'] })
    expect(html.match(/data-mark="ask"/g), 'When and Then are both open').toHaveLength(2)
    const when = partText(html, 'When')
    expect(when).toContain('How often?')
    expect(when).toContain('At what time?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Every day', 'Every weekday', 'Every week', 'Only when I run it', '8:00', '9:00', '13:00', '17:00', 'Another time', 'MOCK', 'Another project']))
    expect(text(html)).toContain('Pick 2 more to finish')
    expect(buttons(html), 'Set it up waits until nothing is left').not.toContain('Set it up')
  })

  it('shows no dead button, and the project buttons are a group named by the question', () => {
    const html = render(planned(reply, TICKET), { projects: ['MOCK'] })
    expect(html).not.toMatch(/<button[^>]*disabled/)
    expect(html).toMatch(/role="group" aria-labelledby="[^"]+"/)
  })

  it('opens the key box at once when the platform lists no project', () => {
    const html = render(planned(reply, TICKET), { projects: [] })
    expect(html).toMatch(/<input[^>]*type="text"/)
    expect(buttons(html)).not.toContain('Another project')
  })
})

describe('the repository row of the set-up card', () => {
  const ROWS: SetupCardReply['rows'] = [
    { kind: 'schedule', text: 'Every weekday at 9am', state: 'understood', note: null },
    { kind: 'look_for', text: 'New releases of FastAPI', state: 'understood', note: null },
    { kind: 'do', text: 'Tell me here', state: 'understood', note: null },
    { kind: 'where', text: 'Here in the chat', state: 'understood', note: null },
  ]
  const reply: SetupCardReply = { ...SETUP, rows: ROWS, parts: [] }
  const TYPED_WORDS = 'Every weekday at 9am, check FastAPI for new releases'
  const match = (repo: string, what: string) => ({ kind: 'github' as const, repo, what, why: 'On the reviewed list.', releases: 'published' as const, newest: '0.121.0', already_listed: null, found_by: 'reviewed_list' as const, stars: null })
  const partText = (html: string) => text((html.split('data-part="Watch"')[1] ?? '').split('data-part=')[0]?.replace(/^[^>]*>/, '').replace(/<[^>]*$/, '') ?? '')

  it('fills the repository with the one clear match, with a tick, Change and where it was found', () => {
    const html = render(card(reply, TYPED_WORDS), { found: { name: 'FastAPI', answer: { status: 'found', matches: [match('fastapi/fastapi', 'FastAPI web framework')] } } })
    const watch = partText(html)
    expect(watch).toContain('fastapi/fastapi')
    expect(watch).toContain('Found on GitHub')
    expect(buttons(html)).toContain('Change the repository')
    expect(html.match(/data-mark="ask"/g)).toBeNull()
  })

  it('shows several matches as buttons with what each is, and Another repository', () => {
    const html = render(card(reply, TYPED_WORDS), { found: { name: 'FastAPI', answer: { status: 'found', matches: [match('fastapi/fastapi', 'FastAPI web framework'), match('tiangolo/fastapi', 'An older address')] } } })
    expect(partText(html)).toContain('Which repository should I watch?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['fastapi/fastapi FastAPI web framework', 'tiangolo/fastapi An older address', 'Another repository']))
    expect(text(html)).toContain('Pick 1 more to finish')
  })

  it('never fills the row from one match found by searching GitHub: it is a button with its stars, marked as found by searching', () => {
    const searched = { ...match('someone/fastapi-fork', 'A fork'), found_by: 'github_search' as const, stars: 1234 }
    const html = render(card(reply, TYPED_WORDS), { found: { name: 'FastAPI', answer: { status: 'found', matches: [searched] } } })
    expect(partText(html)).toContain('Which repository should I watch?')
    expect(buttons(html).some((one) => one.includes('someone/fastapi-fork') && one.includes('1,234 stars') && one.includes('found by searching GitHub'))).toBe(true)
    expect(partText(html)).not.toContain('Found on GitHub')
    expect(text(html)).toContain('Pick 1 more to finish')
  })

  it('shows only Another repository, with its hint, when the finder knows none', () => {
    const html = render(card(reply, TYPED_WORDS), { found: { name: 'FastAPI', answer: { status: 'not_known', message: 'I don’t know it.' } } })
    expect(partText(html)).toContain('The public repository to watch, as owner/name.')
    expect(html).toMatch(/<input[^>]*type="text"/)
    expect(buttons(html)).not.toContain('Another repository')
  })

  it('says it is looking while the finder works, and counts the row as open', () => {
    const html = render(card(reply, TYPED_WORDS))
    expect(partText(html)).toContain('Looking for the repository')
    expect(text(html)).toContain('Pick 1 more to finish')
  })
})

describe('the finder’s trouble and the agent’s own boxes on the set-up card', () => {
  const ROWS: SetupCardReply['rows'] = [
    { kind: 'schedule', text: 'Every weekday at 9am', state: 'understood', note: null },
    { kind: 'look_for', text: 'New releases of FastAPI', state: 'understood', note: null },
    { kind: 'do', text: 'Create a Jira ticket for each new one', state: 'understood', note: null },
    { kind: 'where', text: 'In the MOCK project', state: 'understood', note: null },
  ]
  const reply: SetupCardReply = { ...SETUP, rows: ROWS, parts: [] }
  const WORDS = 'Every weekday at 9am, check FastAPI for new releases and create a Jira ticket in MOCK'
  const watchText = (html: string) => text((html.split('data-part="Watch"')[1] ?? '').split('data-part=')[0]?.replace(/^[^>]*>/, '').replace(/<[^>]*$/, '') ?? '')
  const withPlan = (): CardStart => {
    const form = cardFrom(reply.name, ROWS, WORDS, [])
    const answer = {
      decision: 'use_one',
      agents: [
        {
          card: {
            card_id: 'crd_checker',
            name: 'Release checker',
            inputs: [
              { name: 'GitHub repository', kind: 'github_repo', what: 'The repository to read.', example: 'langchain-ai/langgraph' },
              { name: 'Jira project', kind: 'jira_project', what: 'The Jira project that gets the ticket.', example: 'MOCK' },
            ],
            blocks: [{ say: 'Read the releases.', tool: 'github.read_releases' }, { say: 'Create a ticket.', tool: 'jira.create_ticket' }],
          },
          values: { 'GitHub repository': 'fastapi/fastapi', 'Jira project': 'MOCK' },
          part: '',
          missing: [],
        },
      ],
      reason: '',
      questions: [],
    } as unknown as PlanOut
    return { form: { ...form, typed: { github_repo: 'fastapi/fastapi', github_repo_found: '1' } }, plan: { task: taskWithoutSchedule(form.rows), answer }, draftId: null, similar: null }
  }

  it('draws no text box for the agent’s Jira project or GitHub repository once the plan is loaded', () => {
    const html = render(<SetupCard start={withPlan()} />, { projects: ['MOCK'] })
    expect(html).not.toMatch(/<input[^>]*type="text"/)
    expect(text(html)).not.toContain('The Jira project that gets the ticket.')
    expect(text(html)).not.toContain('The repository to read.')
    expect(watchText(html)).toContain('fastapi/fastapi')
  })

  it('says GitHub did not check, in the finder’s own message, with Another repository', () => {
    const html = render(card(reply, WORDS), { found: { name: 'FastAPI', answer: { status: 'not_checked', message: 'GitHub did not answer.' } } })
    expect(watchText(html)).toContain('GitHub did not answer.')
    expect(watchText(html)).not.toContain('The public repository to watch')
    expect(html).toMatch(/<input[^>]*type="text"/)
  })

  it('says it is only for an Operator when the platform refuses (403), and still lets the key be typed', () => {
    const html = render(card(reply, WORDS), { findFailed: { name: 'FastAPI', error: new ApiError(403, { detail: 'Operators only' }) } })
    expect(watchText(html)).toContain('Only an Operator can look a repository up.')
    expect(html).toMatch(/<input[^>]*type="text"/)
  })

  it('says GitHub could not be reached when the network fails, never “no match”', () => {
    const html = render(card(reply, WORDS), { findFailed: { name: 'FastAPI', error: new TypeError('Failed to fetch') } })
    expect(watchText(html)).toContain('I couldn’t reach GitHub just now.')
    expect(watchText(html)).not.toContain('I don’t know it')
  })

  it('does not ask the finder, and says why, for someone who is not an Operator', () => {
    const html = render(card(reply, WORDS), { who: { id: 'bob', display: 'Bob', roles: ['approver'] } })
    expect(watchText(html)).toContain('Only an Operator can look a repository up.')
    expect(watchText(html)).not.toContain('Looking for the repository')
  })

  it('offers Another repository at once while it looks, so nobody waits on the finder', () => {
    const html = render(card(reply, WORDS))
    expect(watchText(html)).toContain('Looking for the repository on GitHub…')
    expect(html).toMatch(/<input[^>]*type="text"/)
  })
})

describe('the lead and the footer say the same count', () => {
  const ROWS: SetupCardReply['rows'] = [
    { kind: 'schedule', text: 'Every weekday', state: 'understood', note: null },
    { kind: 'look_for', text: 'New releases of FastAPI', state: 'understood', note: null },
    { kind: 'do', text: 'Tell me here', state: 'understood', note: null },
    { kind: 'where', text: 'Here in the chat', state: 'understood', note: null },
  ]
  const reply: SetupCardReply = { ...SETUP, rows: ROWS, parts: [] }
  const WORDS = 'Every weekday, check FastAPI for new releases'
  const match = (repo: string, what: string) => ({ kind: 'github' as const, repo, what, why: 'On the reviewed list.', releases: 'published' as const, newest: '0.121.0', already_listed: null, found_by: 'reviewed_list' as const, stars: null })
  const ONE = { status: 'found' as const, matches: [match('fastapi/fastapi', 'FastAPI web framework')] }
  const leadCount = (sentence: string | null): number => {
    if (sentence === null || !sentence.includes('Pick')) return 0
    return /Pick the (\d+) missing parts/.exec(sentence)?.[1] === undefined ? 1 : Number(/Pick the (\d+) missing parts/.exec(sentence)?.[1])
  }
  const footerCount = (html: string): number => Number(/Pick (\d+) more to finish/.exec(text(html))?.[1] ?? 0)

  it('with one clear match and no time, both say 1', () => {
    const lead = sayOf(reply, 'operator', { plan: null, matches: [{ repo: 'fastapi/fastapi', what: 'FastAPI web framework', searched: false, stars: null }] })
    const html = render(card(reply, WORDS), { found: { name: 'FastAPI', answer: ONE } })
    expect(footerCount(html)).toBe(1)
    expect(leadCount(lead)).toBe(footerCount(html))
  })

  it('with nothing found yet, both say 2', () => {
    const lead = sayOf(reply, 'operator')
    const html = render(card(reply, WORDS))
    expect(footerCount(html)).toBe(2)
    expect(leadCount(lead)).toBe(footerCount(html))
  })
})

describe('a choice shows in its row whatever state the row was in', () => {
  const answer = (inputs: readonly { name: string; kind: string; what: string }[], tools: readonly string[]) =>
    ({
      decision: 'use_one',
      agents: [{ card: { card_id: 'crd_x', name: 'Checker', inputs: inputs.map((one) => ({ ...one, example: '' })), blocks: tools.map((tool) => ({ say: 'Do it.', tool })) }, values: {}, part: '', missing: [] }],
      reason: '',
      questions: [],
    }) as unknown as PlanOut
  const partText = (html: string, key: string) => text((html.split(`data-part="${key}"`)[1] ?? '').split('data-part=')[0]?.replace(/^[^>]*>/, '').replace(/<[^>]*$/, '') ?? '')

  it('asks where to read in Watch without promising a Jira write', () => {
    const rows: SetupCardReply['rows'] = [
      { kind: 'schedule', text: 'Every Monday at 9am', state: 'understood', note: null },
      { kind: 'look_for', text: 'Open bug tickets in KAN', state: 'understood', note: null },
      { kind: 'do', text: 'Sum them up', state: 'understood', note: null },
      { kind: 'where', text: '', state: 'missing', note: null },
    ]
    const form = cardFrom('Bug summary', rows, 'Summarise open bugs in KAN', [])
    const plan = answer([{ name: 'Jira project', kind: 'jira_project', what: 'Where to read.' }], ['jira.search', 'jira.read_ticket'])
    const start: CardStart = { form, plan: { task: taskWithoutSchedule(form.rows), answer: plan }, draftId: null, similar: null }
    const html = render(<SetupCard start={start} />, { projects: ['MOCK'] })
    expect(partText(html, 'Watch')).toContain('Which Jira project should I read from?')
    expect(partText(html, 'Watch')).toContain('Keep KAN')
    expect(partText(html, 'Watch')).toContain('MOCK')
    expect(text(html)).toContain('Pick 2 more to finish')
    expect(partText(html, 'Then')).toContain('Where should the result go?')
    expect(text(html)).not.toContain('Create 1 Jira ticket')
    expect(text(html)).not.toContain('Each ticket needs')
    const subject = rows.map(row => row.kind === 'look_for' ? { ...row, text: 'Open bug tickets' } : row)
    const blank = cardFrom('Open bugs', subject, 'Summarise open Jira bugs.', [])
    const unlisted = render(<SetupCard start={{ ...start, form: blank, plan: null }} />, { projects: ['MOCK'] })
    expect(partText(unlisted, 'Watch')).toContain('Which Jira project should I read from?')
    expect(buttons(unlisted)).toContain('MOCK')
    expect(partText(unlisted, 'Watch')).not.toContain('Keep')
    expect(partText(unlisted, 'Then')).toContain('Where should the result go?')
    const stale = answer([], ['jira.create_ticket'])
    for (const projects of [undefined, [], ['MOCK'], ['KAN']]) {
      const reopened = { ...start, plan: { task: taskWithoutSchedule(form.rows), answer: stale } }
      const shown = text(render(<SetupCard start={reopened} />, projects ? { projects } : {}))
      expect(shown).toContain('Where should the result go?')
      expect(shown).not.toContain('Create 1 Jira ticket')
      expect(shown).not.toContain('Ask an Approver')
    }
  })

  it.each(['Don’t send anything.', "Please don't create tickets or send any messages.", 'Never email or share this.', 'Do not write any Jira tickets.', 'But do not ever ping anyone.'])('keeps a read-only report out of setup and the alternate drafter after “%s”', (restriction) => {
    const note = 'I can explain this plan here. Scheduled delivery to this chat isn’t available. Nothing has been sent.'
    const rows: SetupCardReply['rows'] = [
      { kind: 'schedule', text: 'Every Monday at 9 am', state: 'understood', note: null },
      { kind: 'look_for', text: 'Open bug tickets in MOCK', state: 'understood', note: null },
      { kind: 'do', text: 'Sum them up', state: 'understood', note: null },
      { kind: 'where', text: '', state: 'missing', note },
    ]
    const form = { ...cardFrom('Open bugs', rows, 'Summarise open bugs in MOCK.', []), constraints: [{ text: restriction, note: null, blocks_delivery: true }] }
    const start: CardStart = { form, plan: null, draftId: null, similar: null }
    const html = render(<SetupCard start={start} anyBlock={<button>Build elsewhere</button>} correctPlan={() => undefined} />, { projects: ['MOCK'] })
    expect(partText(html, 'Then')).toContain(note)
    expect(buttons(html)).toContain('Explain the plan here')
    expect(text(html)).not.toMatch(/Build elsewhere|Set it up|where it goes|Pick 1 more/)
  })

  it('keeps a delivery restriction after the schedule changes and the Where note is regenerated', () => {
    const rows: SetupCardReply['rows'] = [
      { kind: 'schedule', text: 'Every Friday at 9 am', state: 'understood', note: null },
      { kind: 'look_for', text: 'Open bug tickets in MOCK', state: 'understood', note: null },
      { kind: 'do', text: 'Sum them up', state: 'understood', note: null },
      { kind: 'where', text: '', state: 'missing', note: 'I couldn’t tell from your words.' },
    ]
    const report = cardFrom('Open bugs', rows, 'Summarise open bugs in MOCK.', [])
    const show = (blocks_delivery: boolean) => {
      const form = { ...report, constraints: [{ text: blocks_delivery ? 'Keep it here.' : 'Never post to Teams.', note: null, blocks_delivery }] }
      const start: CardStart = { form, plan: null, draftId: null, similar: null }
      return text(render(<SetupCard start={start} anyBlock={<button>Build elsewhere</button>} />, { projects: ['MOCK'] }))
    }
    expect(show(true)).toContain('No delivery is scheduled.')
    expect(show(true)).not.toMatch(/Build elsewhere|Set it up|where it goes|I couldn’t tell/)
    expect(show(false)).toContain('Where should the result go?')
  })

  it('keeps a cached Jira step and the alternate drafter out of an unfinished field check', () => {
    const rows: SetupCardReply['rows'] = [
      { kind: 'schedule', text: 'Every Monday at 9 am', state: 'understood', note: null },
      { kind: 'look_for', text: 'Open bug tickets in MOCK', state: 'understood', note: null },
      { kind: 'do', text: 'Sum them up', state: 'understood', note: null },
      { kind: 'where', text: '', state: 'missing', note: null },
    ]
    const checking = changeRow(cardFrom('Open bugs', rows, 'Summarise open bugs in MOCK.', []), 3, 'Create a Jira ticket in MOCK')
    const field = checking.rows[3]
    if (!field) throw new Error('No destination')
    const stale = { task: taskWithoutSchedule(checking.rows), answer: answer([], ['jira.create_ticket']) }
    for (const form of [checking, afterPartCheck(checking, field, null), afterPartCheck(checking, field, { state: 'cant_do' })]) {
      const start: CardStart = { form, plan: stale, draftId: null, similar: null }
      const html = render(<SetupCard start={start} anyBlock={<button>Build elsewhere</button>} />, { projects: ['MOCK'] })
      expect(text(html)).not.toMatch(/Ask an Approver|Build elsewhere|Set it up/)
    }
  })

  it('shows a project picked while the Where part already said “In Jira”, with Change', () => {
    const rows: SetupCardReply['rows'] = [
      { kind: 'schedule', text: 'Every weekday at 9am', state: 'understood', note: null },
      { kind: 'look_for', text: 'New releases of langchain-ai/langgraph', state: 'understood', note: null },
      { kind: 'do', text: 'Create a Jira ticket', state: 'understood', note: null },
      { kind: 'where', text: 'In Jira', state: 'understood', note: null },
    ]
    const form = cardFrom('Release check', rows, 'x', [])
    const start: CardStart = { form: { ...form, typed: { jira_project: 'MOCK' } }, plan: { task: taskWithoutSchedule(form.rows), answer: answer([{ name: 'Jira project', kind: 'jira_project', what: 'The project.' }], ['jira.create_ticket']) }, draftId: null, similar: null }
    const html = render(<SetupCard start={start} />, { projects: ['MOCK'] })
    expect(partText(html, 'Then')).toContain('Create 1 Jira ticket in MOCK')
    expect(buttons(html)).toContain('Change the Jira project')
    expect(html.match(/data-mark="ask"/g)).toBeNull()
  })

  it('shows a repository picked when the words name no software, with Change', () => {
    const rows: SetupCardReply['rows'] = [
      { kind: 'schedule', text: 'Every weekday at 9am', state: 'understood', note: null },
      { kind: 'look_for', text: 'New releases', state: 'understood', note: null },
      { kind: 'do', text: 'Tell me here', state: 'understood', note: null },
      { kind: 'where', text: 'Here in the chat', state: 'understood', note: null },
    ]
    const form = cardFrom('Release check', rows, 'x', [])
    const start: CardStart = { form: { ...form, typed: { github_repo: 'langchain-ai/langgraph' } }, plan: { task: taskWithoutSchedule(form.rows), answer: answer([{ name: 'GitHub repository', kind: 'github_repo', what: 'The repository.' }], ['github.read_releases']) }, draftId: null, similar: null }
    const html = render(<SetupCard start={start} />)
    expect(partText(html, 'Watch')).toContain('langchain-ai/langgraph')
    expect(buttons(html)).toContain('Change the repository')
    expect(html.match(/data-mark="ask"/g)).toBeNull()
  })
})

describe('a place the key can reach is picked from a list, never typed alone', () => {
  const ROWS: SetupCardReply['rows'] = [
    { kind: 'schedule', text: 'Every weekday at 9am', state: 'understood', note: null },
    { kind: 'look_for', text: 'New releases', state: 'understood', note: null },
    { kind: 'do', text: 'Tell me here', state: 'understood', note: null },
    { kind: 'where', text: 'Here in the chat', state: 'understood', note: null },
  ]
  const input = (kind: string, name: string) => ({ name, kind, what: 'It reads this.', example: '' })
  const start = (kind: string, name: string, typed: Record<string, string> = {}): CardStart => {
    const form = cardFrom('Checker', ROWS, 'x', [])
    const answer = { decision: 'use_one', agents: [{ card: { card_id: 'crd_x', name: 'Checker', inputs: [input(kind, name)], blocks: [] }, values: {}, part: '', missing: [] }], reason: '', questions: [] } as unknown as PlanOut
    return { form: { ...form, typed }, plan: { task: taskWithoutSchedule(form.rows), answer }, draftId: null, similar: null }
  }
  const github = (places?: PlaceChoicesOut) => render(<SetupCard start={start('github_repo', 'GitHub repository')} />, places ? { places } : {})
  const page = (places?: PlaceChoicesOut, typed: Record<string, string> = {}) => render(<SetupCard start={start('confluence_page', 'Confluence page', typed)} />, places ? { places } : {})

  it('offers the repositories the key reaches as picks, with Another repository', () => {
    const html = github(githubPlaces as PlaceChoicesOut)
    expect(text(html)).toContain('Which GitHub repository should it read?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['langchain-ai/langgraph', 'codesparks/ops-runbooks', 'Another repository']))
    expect(html).not.toMatch(/<input[^>]*type="text"/)
  })

  it('says why the key could not list them, and with no picks opens the box', () => {
    const html = github({ kind: 'github_repo', choices: [], why_short: 'GitHub had a problem.' })
    expect(text(html)).toContain('GitHub had a problem.')
    expect(buttons(html)).not.toContain('Another repository')
    expect(html).toMatch(/<input[^>]*type="text"/)
  })

  it('asks for a Confluence page with its titles as picks, whose value is the page id', () => {
    const html = page({ ...(pagePlaces as PlaceChoicesOut), why_short: null })
    expect(text(html)).toContain('Which Confluence page should it read?')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Software inventory', 'Another page']))
    expect(html).not.toMatch(/<input[^>]*type="text"/)
    expect(html).not.toContain('123456')
  })

  it('shows why the pages could not be listed beside the team’s own, which stay picks', () => {
    const html = page(pagePlaces as PlaceChoicesOut)
    expect(text(html)).toContain('Confluence could not list the pages (503).')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Software inventory', 'Another page']))
  })

  it('shows a page picked by its title, with Change, and no question left', () => {
    const html = render(<SetupCard start={start('confluence_page', 'Confluence page', { '0:Confluence page': '123456' })} />, { places: { ...(pagePlaces as PlaceChoicesOut), why_short: null } })
    expect(text(html)).toContain('Software inventory')
    expect(buttons(html)).toContain('Change the Confluence page')
    expect(html.match(/data-mark="ask"/g)).toBeNull()
  })
})

describe('a workflow that runs only when someone presses Run now', () => {
  const TYPED_BY_HAND = 'On demand, sum up the tickets we closed this week'
  const BY_HAND: SetupCardReply = { ...SETUP, rows: SETUP.rows.map((row) => (row.kind === 'schedule' ? { ...row, text: 'On demand' } : row)) }
  const partText = (html: string, key: string) =>
    text(
      (html.split(`data-part="${key}"`)[1] ?? '')
        .split('data-part=')[0]
        ?.replace(/^[^>]*>/, '')
        .replace(/<[^>]*$/, '') ?? '',
    )

  it('says Only when I run it under When, with no time zone and no time to ask', () => {
    const html = render(card(BY_HAND, TYPED_BY_HAND))
    expect(partText(html, 'When')).toContain('Only when I run it')
    expect(partText(html, 'When')).not.toMatch(/Singapore|SGT|at what time/)
  })

  it('keeps Only when I run it under When once Set it up is pressed', () => {
    const form = cardFrom(BY_HAND.name, BY_HAND.rows, TYPED_BY_HAND, BY_HAND.parts)
    const html = render(<PartsList parts={frozenParts(form, null, null)} />)
    expect(partText(html, 'When')).toBe('Will do: When Only when I run it')
  })

  it('says Live, and that it runs only when you press Run now, once it is on', () => {
    const html = building({ planner: view(deployed), useCase: { ...ON, schedule: null, next_run_at: null } })
    expect(pill(html)).toBe('Live')
    expect(text(html)).toContain('The check passed, so it’s live. Runs only when you press Run now.')
  })
})

describe('what the card knows about the software it watches', () => {
  const plan = { task: 'Check it', answer: planUseOne as PlanOut }
  const reply: SetupCardReply = { ...SETUP, rows: [{ kind: 'look_for', text: 'New releases of langchain-ai/langgraph', state: 'understood', note: null }, ...SETUP.rows.filter((row) => row.kind !== 'look_for')] }
  const form = cardFrom(reply.name, reply.rows, TYPED, reply.parts)

  it('says the version they run under Watch, from the watchlist, when the software is on it', () => {
    const html = render(<SetupCard start={{ form, plan: { ...plan, task: taskWithoutSchedule(form.rows) }, draftId: null, similar: null }} />, { watched: statuses as WatchlistView })
    expect(text(html)).toContain('You run 1.2.14')
  })

  it('names the repository once after Set up, not again as a value', () => {
    const html = renderToStaticMarkup(<PartsList parts={frozenParts(form, planView(planUseOne as PlanOut, form.rows), null)} short />)
    expect(text(html)).toContain('New releases of langchain-ai/langgraph')
    expect(text(html)).not.toContain('GitHub repository: langchain-ai/langgraph')
  })
})

describe('the set-up card after Set up', () => {

  it('shows nothing of the line before the build log says the blocks were added, and no button before it has replayed', () => {
    const html = building({ setUp: { ...HELD, at: Date.now() + 60_000 } })
    expect(pill(html)).toBe('Building')
    expect(text(html)).toContain('Starting…')
    expect(html.match(/<li[^>]*data-off="true"/g)?.length, 'each of the four steps waits').toBe(4)
    expect(buttons(html)).toEqual([])
  })

  it('shows nothing claimed while Deploy to live has not been read', () => {
    const html = render(<Building useCaseId={CREATED.use_case_id} title="LangGraph release check" parts={[]} newAgents={[]} draftKept={false} />)
    expect(pill(html)).toBe('Building')
    expect(buttons(html)).toEqual([])
  })

  it('is a Draft with Deploy to live as its one button once the log has replayed, with the safety checker’s note and the yes ringed', () => {
    const html = building()
    expect(pill(html)).toBe('Draft')
    expect(html).not.toContain('data-off')
    expect(text(html)).toContain('I added an approval step. Before each ticket is made, an Approver must approve it in the Portal.')
    expect(text(html)).toContain('Ready to deploy to live.')
    expect(html, 'the yes the safety checker added is ringed').toContain('data-added="true"')
    expect(buttons(html)).toEqual(['Send for approval'])
    expect(text(html), 'nothing is tested or turned on until the person decides').not.toContain('Test run…')
  })

  const approvesRow = (html: string) => text(/<li[^>]*data-part="Approves"[^>]*>([\s\S]*?)<\/li>/.exec(html)?.[1] ?? '').replace(/^Will do: /, '')
  const unkept = { write: 'Make the ticket', kept: false, words: 'Nothing waits for an Approver on each run before each ticket is made.', from_words: false }

  it('says in its Approves row that an Approver approves once, and then each run, when an Ask an Approver step stands before a write', () => {
    const html = building()
    expect(approvesRow(html)).toBe('Approves An Approver, once, before it goes live. Then any Approver except you, on each run.')
    expect(text(html)).not.toContain('Approval step')
    expect(text(html)).not.toContain('Remove the step')
    expect(text(html)).not.toContain('Put it back')
  })

  it('says its runs ask nobody when no step stands before a write, and the person’s words make no difference', () => {
    expect(approvesRow(building({ planner: { ...READY, approval_steps: [unkept] } }))).toBe('Approves An Approver, once, before it goes live. Its runs ask nobody.')
    expect(approvesRow(building({ planner: { ...READY, approval_steps: [] } }))).toBe('Approves An Approver, once, before it goes live. Its runs ask nobody.')
  })

  it('leaves the Approves row out until the platform has said where Deploy to live stands, and while the log replays', () => {
    expect(approvesRow(render(<Building useCaseId={CREATED.use_case_id} title="LangGraph release check" parts={[]} newAgents={[]} draftKept={false} />))).toBe('')
    expect(approvesRow(building({ setUp: { ...HELD, at: Date.now() + 60_000 } }))).toBe('')
  })

  it('says once, in the Approves row, why nobody has to approve one that only reads, and the one button is Deploy to live', () => {
    const html = building({ planner: view(readsOnly) })
    expect(approvesRow(html)).toBe('Approves Nobody. It only reads and reports.')
    expect(text(html)).not.toContain('so it goes live without an Approver')
    expect(buttons(html)).toEqual(['Deploy to live'])
  })

  it('says the approval is off beside Deploy to live while approval is off, and the one button is Deploy to live', () => {
    const html = building({ planner: view(approvalOff) })
    expect(approvesRow(html)).toMatch(/^Approves Nobody\b.*Approval is off\./)
    expect(text(html)).toContain('Approval is off, so it goes live as soon as you deploy it.')
    expect(buttons(html)).toEqual(['Deploy to live'])
  })

  it('says it can’t read the workflow, with Try again, and offers no Send for approval while it doesn’t know', () => {
    const html = building({ unread: true })
    expect(text(html)).toContain('I couldn’t read the workflow just now, so it can’t be sent.')
    expect(buttons(html)).toEqual(['Try again'])
  })

  it('waits for an Approver with the waiting line and no button, since nobody can approve their own draft', () => {
    const html = building({ planner: view(waiting) })
    expect(pill(html)).toBe('Waiting for approval')
    expect(text(html)).toContain('Waiting for an Approver. You can’t approve your own draft.')
    expect(buttons(html)).toEqual([])
  })

  it('says it is being deployed, with the Tester at work and no button, while the platform moves, tests and turns it on', () => {
    const html = building({ planner: view(deploying) })
    expect(pill(html)).toBe('Draft')
    expect(text(html)).toContain('being deployed to live now.')
    expect(buttons(html)).toEqual([])
  })

  it('says Live only once the platform says so, with who approved it, that the check passed and when it first runs', () => {
    const html = building({ planner: view(deployed), useCase: ON })
    expect(pill(html)).toBe('Live')
    expect(text(html)).toMatch(/Approved by Bob, and deployed to live\. The check passed, so it’s live\. First run (today|tomorrow|[A-Z][a-z]+day|[A-Z][a-z]{2} \d+ [A-Z][a-z]{2}), 8:00\./)
    expect(buttons(html)).toEqual([])
    expect(text(building({ planner: view(deployedApprovalOff), useCase: ON }))).toContain('Deployed to live with approval off. The check passed, so it’s live.')
  })

  it('is not Live while the workflow is read as a draft and the deploy has not finished', () => {
    expect(pill(building({ planner: view(deploying), useCase: DRAFT }))).toBe('Draft')
  })

  it('stays a Draft when the deploy’s check didn’t pass, says nothing went live, and the one button is Check again (ADR 0066)', () => {
    const html = building({ planner: view(testFailed) })
    expect(pill(html)).toBe('Draft')
    expect(text(html)).toContain('The check stopped, so it never went live.')
    expect(buttons(html)).toEqual(['Check again'])
  })

  it('goes back to Send for approval once Check again is no longer offered, after the 7 days', () => {
    const html = building({ planner: view(testFailed), useCase: { ...DRAFT, test_run_refused: 'Its last test was over 7 days ago.' } })
    expect(buttons(html)).toEqual(['Send for approval'])
  })

  it('says who declined it and why, and offers Deploy to live again', () => {
    const html = building({ planner: view(declined) })
    expect(pill(html), 'a declined draft is still a Draft (W16h A2)').toBe('Draft')
    expect(text(html)).toContain('An Approver declined it: Too risky as it is. Nothing went live.')
    expect(buttons(html)).toEqual(['Send for approval'])
  })

  it('puts the reason in place of Deploy to live when it can’t be pressed, never a dead button', () => {
    const no = { ...READY, can_deploy: false, why_not_deploy: 'This platform isn’t connected to n8n, so nothing can go live.' }
    const html = building({ planner: no })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('This platform isn’t connected to n8n, so nothing can go live.')
    expect(html).not.toMatch(/<button[^>]*disabled/)
  })

  it('lists the checks before deploy, and says Fix 1 check first where Deploy to live would be', () => {
    const html = building({ planner: view(plannerChecks) })
    expect(text(html)).toContain('Checks before deploy')
    expect(html).toContain('aria-label="Not found"')
    expect(text(html)).toContain('GitHub repository langchain-ai/langgraph not found.')
    expect(text(html)).toContain('Jira project MOCK found')
    expect(text(html)).toContain('Fix 1 check first')
    expect(buttons(html)).toEqual([])
  })

  it('gives an Admin Add Slack from a check, the same button the drafted card has, and anyone else only words (ADR 0069)', () => {
    const slack = { state: 'not_added', words: 'Slack isn’t added yet, so the workflow can’t reach it.', system: 'Slack', system_id: 'slack', setting: null } as const
    const no = { ...READY, can_deploy: false, why_not_deploy: 'Fix 1 check first', checks: [slack] }
    expect(buttons(building({ planner: no, who: { ...ALICE, roles: ['operator', 'admin'] } }))).toEqual(['Add Slack'])
    expect(buttons(building({ planner: no }))).toEqual([])
    const bob = building({ planner: no, who: { id: 'bob', display: 'Bob', roles: ['approver'], on_list: true } })
    expect(buttons(bob)).toEqual([])
    expect(text(bob)).toContain('Admins add, update and fix systems.')
  })

  it('draws no checks once the deploy is on its way or on', () => {
    expect(text(building({ planner: { ...view(deploying), checks: view(plannerChecks).checks ?? [] } }))).not.toContain('Checks before deploy')
    expect(text(building({ planner: view(ready) }))).not.toContain('Checks before deploy')
  })

  it('draws Deploy to live even when the set-up is gone from this visit, since the platform holds where it stands', () => {
    const html = building({ setUp: null })
    expect(pill(html)).toBe('Draft')
    expect(buttons(html)).toEqual(['Send for approval'])
    expect(approvesRow(html)).toMatch(/^Approves /)
  })
})

describe('the set-up card tried on practice copies (ADR 0054)', () => {
  const DONE = (simulated as DraftedWorkflowView).simulation as SimulationView
  const tried = (simulation: SimulationView | null): UseCaseSimulationView => ({ use_case_id: CREATED.use_case_id, version: 1, simulation })
  const STILL_TESTS = 'It’s tested once more before it goes live. That test changes nothing.'

  it('leads with the result as the drafted card does, code’s grade first, and never stands in for the test run', () => {
    const words = text(building({ simulation: tried(DONE) }))
    expect(words).toContain('Checked on practice copies: 1 of 6 cases failed, 1 not tried.')
    expect(words.indexOf('Failed Source can’t be found')).toBeLessThan(words.indexOf('Passed Normal run'))
    expect(words).toContain('A failed case doesn’t stop it. You decide.')
    expect(words).toContain(STILL_TESTS)
  })

  it('says so while it is being tried, with each case’s limit, and claims no result', () => {
    const running: SimulationView = { ...DONE, state: 'running', tried: 0, passed: 0, cases: [] }
    const words = text(building({ simulation: tried(running) }))
    expect(words).toContain('Trying it on practice copies. Each case can take up to 2 minutes.')
    expect(words).not.toContain('passed')
  })

  it('offers Try again as the one button when nothing was tried, only to whoever can start it, never a dead button', () => {
    const notRun: SimulationView = { ...DONE, state: 'not_run', tried: 0, passed: 0, cases: [], said: 'The practice copies didn’t answer, so nothing was tried.', can_try_again: true }
    const again = building({ simulation: tried(notRun) })
    expect(buttons(again)).toEqual(['Try again', 'More'])
    expect(buttons(again)).not.toContain('Send for approval')
    const bob = building({ simulation: tried({ ...notRun, can_try_again: false }) })
    expect(text(bob)).toContain('The practice copies didn’t answer, so nothing was tried.')
    expect(buttons(bob)).not.toContain('Try again')
  })

  it('says nothing of practice systems for a workflow with nothing to try', () => {
    expect(text(building({ simulation: tried(null) }))).not.toContain('practice systems')
  })

  /** ADR 0066, point 2. A Planner layout of our blocks is never refined, so a failed case offers Change, never Fix it. */
  describe('the one button', () => {
    const passed = DONE.cases.filter((one) => one.verdict === 'passed')
    const clear: SimulationView = { ...DONE, cases: passed, tried: passed.length, passed: passed.length, not_tried: [] }

    it('is Send for approval alone once every case passed and every step ran, with one main button', () => {
      const html = building({ simulation: tried(clear) })
      expect(buttons(html)).toEqual(['Send for approval'])
      expect(html.match(/class="[^"]*_primary_[^"]*"/g)?.length).toBe(1)
    })

    it('is Send for approval when a step never ran, since that still sends, and the line says so only after the press', () => {
      const untried: SimulationView = { ...clear, not_tried: [{ block: 'Send to the HR API', why: 'It calls a real address.' }] }
      expect(buttons(building({ simulation: tried(untried) }))).toEqual(['Send for approval'])
    })

    it('is Send for approval where practice isn’t set up here, never a tick', () => {
      const none: SimulationView = { ...DONE, state: 'unavailable', cases: [], tried: 0, passed: 0, not_tried: [] }
      const html = building({ simulation: tried(none) })
      expect(buttons(html)).toEqual(['Send for approval'])
      expect(text(html)).toContain('Practice copies aren’t set up here.')
    })

    it('has no Change when a case failed, only Send anyway in More, and the line says the platform team must fix it (amended 13 Dec, point 1)', () => {
      const html = building({ simulation: tried(DONE) })
      expect(buttons(html)).toEqual(['More'])
      expect(text(html)).toMatch(/Check failed at [^.]+\. The platform team needs to fix it\./)
    })

    it('is Deploy to live while approval is off, and a failed case leaves only Deploy anyway in More', () => {
      expect(buttons(building({ planner: view(approvalOff), simulation: tried(clear) }))).toEqual(['Deploy to live'])
      expect(buttons(building({ planner: view(approvalOff), simulation: tried(DONE) }))).toEqual(['More'])
    })
  })
})

describe('The build panel', () => {
  it('draws the blocks, says what the builder did and lists the checks, with the footnote that holds today', () => {
    const html = render(<BuildPanel id={CREATED.use_case_id} />, { planner: READY })
    expect(text(html), 'not still setting up beside Ready to deploy to live').not.toContain('Setting it up…')
    expect(text(html)).toContain('Set up as a draft. Version 1.')
    expect(text(html), 'no title names n8n').not.toContain('Building in n8n')
    expect(text(html)).toContain('Ready to deploy to live.')
    expect(html).toContain('<svg')
    expect(text(html)).toContain('The blocks fit together.')
    expect(text(html), 'the build log no longer says every write waits, since the card shows each Approval step').not.toContain('Every write waits for approval.')
    expect(text(html)).toContain('The builder saves a draft. It can’t publish by itself.')
    expect(text(html)).not.toContain('Only our blocks')
  })

  it('says where Deploy to live stands in the card’s own words', () => {
    expect(text(render(<BuildPanel id={CREATED.use_case_id} />, { planner: view(waiting) }))).toContain('Waiting for an Approver. You can’t approve your own draft.')
    expect(text(render(<BuildPanel id={CREATED.use_case_id} />, { planner: view(approvalOff) }))).toContain('Approval is off, so it goes live as soon as you deploy it.')
  })

  it('says Live, version 1, published in n8n, only once the platform says so', () => {
    const html = text(render(<BuildPanel id={CREATED.use_case_id} />, { useCase: ON, planner: view(deployed) }))
    expect(html).toContain('Live. Version 1, published in n8n.')
    expect(html).toContain('Set up. Version 1.')
    expect(html).not.toContain('Setting it up…')
  })

  it('says it is still setting up while the log is empty', () => {
    const empty = { ...CREATED, build_log: [], blocks: [] }
    const html = text(render(<BuildPanel id={CREATED.use_case_id} />, { setUp: { ...HELD, created: empty, at: 0 } }))
    expect(html).toContain('Setting it up…')
  })
})
