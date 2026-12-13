import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import agentUseCase from '../../../../contracts/fixtures/cards/use-case.json'
import leftOutUseCase from '../../../../contracts/fixtures/cards/use-case.left-out.json'
import watchlistUseCase from '../../../../contracts/fixtures/builder/use-case.json'
import troubleshooting from '../../../../contracts/fixtures/troubleshooting/failure.json'
import failed from '../../../../contracts/fixtures/views/failure.final.json'
import done from '../../../../contracts/fixtures/views/success.final.json'
import peopleList from '../../../../contracts/fixtures/people/list.json'
import versionedUseCase from '../../../../contracts/fixtures/builder/use-case.versioned.json'
import undoneUseCase from '../../../../contracts/fixtures/builder/use-case.undone.json'
import changed from '../../../../contracts/fixtures/builder/versions.json'
import undone from '../../../../contracts/fixtures/builder/versions.undone.json'
import noSandboxFixture from '../../../../contracts/fixtures/builder/workflow-change.unavailable.json'
import changeopen from '../../../../contracts/fixtures/builder/change.open.json'
import changereadback from '../../../../contracts/fixtures/builder/change.read-back.json'
import changechecked from '../../../../contracts/fixtures/builder/change.checked.json'
import approverChange from '../../../../contracts/fixtures/builder/deploy-approval.change.bob.json'
import changechecks from '../../../../contracts/fixtures/builder/change.checks.json'
import changefailedpractice from '../../../../contracts/fixtures/builder/change.failed-practice.json'
import changeflagged from '../../../../contracts/fixtures/builder/change.flagged.json'
import changefixoffered from '../../../../contracts/fixtures/builder/change.fix-offered.json'
import changefixing from '../../../../contracts/fixtures/builder/change.fixing.json'
import changefixed from '../../../../contracts/fixtures/builder/change.fixed.json'
import changeapprovaloff from '../../../../contracts/fixtures/builder/change.approval-off.json'
import changedeployingoff from '../../../../contracts/fixtures/builder/change.deploying-approval-off.json'
import changewaiting from '../../../../contracts/fixtures/builder/change.waiting.json'
import changelive from '../../../../contracts/fixtures/builder/change.live.json'
import changedeclined from '../../../../contracts/fixtures/builder/change.declined.json'
import canChangeFixture from '../../../../contracts/fixtures/builder/workflow-change.json'
import againReady from '../../../../contracts/fixtures/builder/deploy-again.ready.json'
import againWaiting from '../../../../contracts/fixtures/builder/deploy-again.waiting.json'
import againTestFailed from '../../../../contracts/fixtures/builder/deploy-again.test-failed.json'
import againNothingMoved from '../../../../contracts/fixtures/builder/deploy-again.nothing-moved.json'
import changedOutside from '../../../../contracts/fixtures/builder/use-case.changed-outside.json'
import freeInN8n from '../../../../contracts/fixtures/builder/use-case.n8n.json'
import turnedOn from '../../../../contracts/fixtures/builder/use-case.turned-on.json'
import liveApprovalOff from '../../../../contracts/fixtures/builder/use-case.live-approval-off.json'
import simulated from '../../../../contracts/fixtures/builder/drafted.simulated.json'
import draftedTestFailed from '../../../../contracts/fixtures/builder/drafted.test-failed.json'
import { App } from '../../App'
import { ApiError, type ApiClient } from '../../api/client'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { DeployAgainView, WorkflowChangeOut, DraftedItemView, DraftedWorkflowView, Me, PersonOut, RunView, SimulationView, TroubleshootingOut, UseCaseN8nView, UseCaseSimulationView, UseCaseView, VersionView, WatchlistView } from '../../api/types'
import { keys } from '../../api/queries'
import { deployAgainKey, draftedKey } from '../../api/draftedQueries'
import statuses from '../../../../contracts/fixtures/watchlist/statuses.json'
import type { LastRun } from './workflow'
import { CHANGED_OUTSIDE, formatterFactory } from './workflow'
import { saveScheduleOptions } from '../../api/workflowQueries'
import { WhenEditor } from './When'

const noSandbox = noSandboxFixture as WorkflowChangeOut
const canChange = canChangeFixture as WorkflowChangeOut

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'approver'] }
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'] }
const TEAM = (peopleList.people as PersonOut[]).filter((person) => ['alice', 'bob', 'carol'].includes(person.id))

const AGENTS = agentUseCase as UseCaseView
const ALICE_LEFT = 'Not running: Alice is no longer on the People list. An Operator can take it over by saving the schedule.'
const ALICE_NOT_AN_OPERATOR = 'Not running: Alice can no longer run workflows. An Operator can take it over by saving the schedule.'
const CAROL_LEFT = 'Not running: Carol is no longer on the People list. An Operator can take it over by saving the schedule.'
const WATCHLIST = watchlistUseCase as UseCaseView
const NOW = new Date('2026-11-04T15:00:00+08:00')

const STOPPED: LastRun = { run_id: 'run_01JB9', state: 'failed', at: '2026-11-04T02:14:00Z', test: false, declined_by: null, decline_reason: null, approved_by: [], proposed: 0, written: 0, tickets: false, you_can_decide: false, you_can_open: true, retryable: false, reason: 'AgentError', stop: { at: '2026-11-04T02:14:00Z', what_happened: 'An agent could not finish its work.' } }

interface Setup {
  /** The workflow's last run as the platform answers it, changed from a stopped run. */
  readonly last?: Partial<LastRun>
  readonly me?: Me
  readonly useCase?: UseCaseView | Error
  readonly runs?: RunView[]
  readonly id?: string
  readonly advice?: TroubleshootingOut
  /** The versions the platform lists for the workflow at its version. */
  readonly versions?: VersionView[]
  /** The watchlist as the platform answers it, for the watchlist's own page. */
  readonly watchlist?: WatchlistView
  readonly path?: string | undefined
  /** Its version tried on practice systems, as GET /api/v1/use-cases/{id}/simulation answers it. */
  readonly simulation?: SimulationView | null
  /** What GET /api/v1/use-cases/{id}/change answers. Left out, there is no sandbox n8n. */
  readonly change?: WorkflowChangeOut | null
  /** The workflow in the platform's own n8n, as GET /api/v1/use-cases/{id}/n8n answers it. */
  readonly n8n?: UseCaseN8nView
  /** What GET /api/v1/drafted-workflows?use_case_id= answered for the address: the drafted workflow not set up yet that becomes it. */
  readonly drafted?: DraftedItemView[]
  /** What GET /api/v1/use-cases/{id}/deploy-again answered. Left out, no system moved. */
  readonly again?: DeployAgainView
  /** What GET /api/v1/drafted-workflows/{drafted_id} answered for the drafted workflow the draft was set up from. */
  readonly card?: DraftedWorkflowView
}

function render({ me = ALICE, useCase: given = AGENTS, runs = [], id, advice, last, versions, watchlist, path, simulation, change = noSandbox, n8n, drafted, again = againNothingMoved, card }: Setup = {}): string {
  const useCase = last && !(given instanceof Error) ? { ...given, last_run: { ...STOPPED, ...last } } : given
  const session = createDevSession(null)
  const scope = session.cacheScope()
  const useCaseId = id ?? (useCase instanceof Error ? 'uc_gone' : useCase.use_case_id)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', scope], me)
  queryClient.setQueryData(['dev-users'], [ALICE, BOB])
  queryClient.setQueryData(['people', scope], TEAM)
  queryClient.setQueryData(['runs', scope], runs)
  if (watchlist) queryClient.setQueryData(['watchlist', scope], watchlist)
  if (change) queryClient.setQueryData(keys.useCaseChange(scope, useCaseId), change)
  if (n8n) queryClient.setQueryData(['use-case', scope, useCaseId, 'n8n'], n8n)
  if (drafted) queryClient.setQueryData(['drafted', scope, 'list', useCaseId], drafted)
  queryClient.setQueryData(deployAgainKey(scope, useCaseId), again)
  if (card) queryClient.setQueryData(draftedKey(scope, card.drafted_id), card)
  const stopped = runs.find((run) => run.use_case_id === useCaseId && run.state === 'failed')
  if (advice && stopped?.state === 'failed') queryClient.setQueryData(['troubleshoot', scope, stopped.run_id, stopped.last_seq], advice)
  const key = ['use-case', scope, useCaseId]
  if (useCase instanceof Error) queryClient.getQueryCache().build(queryClient, { queryKey: key }).setState({ status: 'error', error: useCase, fetchStatus: 'idle' })
  else queryClient.setQueryData(key, useCase)
  if (versions && !(useCase instanceof Error)) queryClient.setQueryData(['versions', scope, useCaseId, useCase.version], versions)
  if (simulation !== undefined && !(useCase instanceof Error)) {
    const tried: UseCaseSimulationView = { use_case_id: useCaseId, version: useCase.version, simulation }
    queryClient.setQueryData(keys.useCaseSimulation(scope, useCaseId), tried)
  }
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[path ?? `/workflows/${useCaseId}`]}>
          <App now={() => NOW} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

function renderEditor(schedule: UseCaseView['schedule']): string {
  const session = createDevSession(null)
  const queryClient = new QueryClient()
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <WhenEditor schedule={schedule} version={1} isPending={false} save={() => undefined} onDone={() => undefined} />
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const mainOf = (html: string) => /<main\b[\s\S]*<\/main>/.exec(html)?.[0] ?? ''
const buttons = (html: string) => [...mainOf(html).matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))
const sectionText = (html: string, heading: string) => text(new RegExp(`<h2[^>]*>${heading}</h2>([\\s\\S]*?)</section>`).exec(mainOf(html))?.[1] ?? '')

/** The When section's words, without who set it and without the next run, and without the Change button. */
const whenOf = (html: string) =>
  sectionText(html, 'When')
    .replace(/ Next run: .*$/, '')
    .replace(/ Not running: .*$/, '')
    .replace(/ Set by \w+\.$/, '')
    .replace(/ (Change|Set)( (?=[A-Z])|$)/, ' ').trim()
/** The next run, the third fact of the strip under the sentence. */
const nextOf = (html: string) => sectionText(html, 'Next run')
const sentenceOfHtml = (html: string) => text(/<p class="[^"]*sentence[^"]*">([\s\S]*?)<\/p>/.exec(mainOf(html))?.[1] ?? '')

const PUT_BACK = 'Put back the approved version'
const PUT_BACK_OR_SANDBOX = 'Put back the approved version, or change it through a sandbox copy.'
const PUT_BACK_TO_UNDO = 'Put back the approved version to undo the change.'
const AN_OPERATOR_PUTS_IT_BACK = 'An Operator can put back the approved version.'

describe('a workflow page', () => {
  it('shows the kind line, its name, and whether it is on', () => {
    const html = render()
    expect(text(/<h1\b[^>]*>([\s\S]*?)<\/h1>/.exec(html)?.[1] ?? '')).toBe('LangGraph release check')
    expect(text(mainOf(html))).toContain('Workflow LangGraph release check')
    expect(mainOf(html)).toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
  })

  it('says why a workflow that could not move to n8n starts no run, and never gives a next run', () => {
    const refused = 'Not running. n8n did not take it yet, so it can’t run on its schedule. The platform tries again every minute. If this stays, ask for help.'
    const schedule = { day: 'tuesday', at: '07:30', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null } as const
    const html = text(mainOf(render({ useCase: { ...AGENTS, schedule, next_run_at: null, move_refused: refused } })))
    expect(html).toContain(refused)
    expect(html).not.toContain('Not scheduled')
    expect(html).not.toMatch(/Next run (Mon|Tue|Wed|Thu|Fri|Sat|Sun)/)
  })

  it('says it moves to its own n8n workflow after the run that holds it back, and only then', () => {
    expect(text(mainOf(render({ useCase: { ...AGENTS, moving_to_n8n: true } })))).toContain('Moving to n8n after this run.')
    expect(text(mainOf(render()))).not.toContain('Moving to n8n')
  })

  it('says what it does in one sentence built from what the platform stored, never a guessed time', () => {
    expect(sentenceOfHtml(render())).toBe('Check langchain-ai/langgraph on GitHub for a new release when an Operator presses Run now. If there is one, create an upgrade ticket in Jira project MOCK, after approval.')
    const html = render({ useCase: { ...AGENTS, next_run_at: '2026-11-05T00:00:00Z', schedule: { day: 'every_day', at: '08:00', time_zone: 'Asia/Singapore', owner_name: 'Alice' } } })
    expect(sentenceOfHtml(html)).toBe('Every day at 8:00, check langchain-ai/langgraph on GitHub for a new release. If there is one, create an upgrade ticket in Jira project MOCK, after approval.')
  })

  it('draws its steps as the flow diagram, with a tag under each, and no state until a run is read', () => {
    const line = text(/<ol[^>]*aria-label="Steps"[\s\S]*?<\/ol>/.exec(mainOf(render()))?.[0] ?? '')
    expect(mainOf(render())).not.toMatch(/<li [^>]*data-state=/)
    expect(mainOf(render())).toMatch(/<h2 id="flow-steps">Steps<\/h2>/)
    expect(line).toContain('Run now No system access')
    expect(line).toContain('Check release Reads only')
    expect(line).toContain('Ask an Approver Waits for approval')
    expect(line).toContain('Create Jira tickets Writes after approval')
  })

  it('keeps what it was set up without as a Left out line, and none when nothing was left out', () => {
    const line = 'Left out: “colour them by team”. It was set up without that part.'
    expect(text(mainOf(render({ useCase: leftOutUseCase as UseCaseView })))).toContain(line)
    expect(text(mainOf(render()))).not.toContain('Left out')
  })

  it('says quietly whose key was renewed after its version was deployed, and nothing when none was', () => {
    const renewed: UseCaseView = { ...AGENTS, keys_renewed: [{ system: 'Jira', by: 'Carol', at: '2026-11-04T02:02:00Z' }] }
    const main = mainOf(render({ useCase: renewed }))
    expect(text(main)).toContain('Jira Key renewed by Carol, today 10:02.')
    expect(main, 'a renewal pauses nothing, so it is no alert').not.toMatch(/role="alert"[^>]*>[^<]*Key renewed/)
    expect(text(mainOf(render()))).not.toContain('Key renewed')
  })

  it('says when it runs, when it runs next, and who says yes', () => {
    const html = render()
    expect(whenOf(html)).toBe('Runs only when you press Run now.')
    expect(mainOf(html), 'a workflow with no schedule has no next run to give').not.toContain('>Next run</h2>')
    expect(sectionText(html, 'Who approves')).toBe('Any Approver but you, in the Portal. The writes after the Ask an Approver step wait for that yes on each run. Approvers get a notice in Teams. Nobody approves their own work. The workflow’s owner, whoever starts a run and whoever retries it can’t approve that run.')
  })

  it('says how many Approvers its Ask an Approver step asks (walk 4, minor 11)', () => {
    const two: UseCaseView = { ...AGENTS, plan: AGENTS.plan.map((block) => (block.kind === 'approval' ? { ...block, approvers: 2 } : block)) }
    expect(sectionText(render({ useCase: two }), 'Who approves')).toMatch(/^2 Approvers but you, one after the other, in the Portal\. The writes after the Ask an Approver step wait for that yes on each run\. Approvers get a notice in Teams\./)
  })

  it('walk 8: a workflow whose Ask an Approver step has no write after it never talks of writes after it', () => {
    const none: UseCaseView = { ...AGENTS, plan: AGENTS.plan.filter((block) => block.kind !== 'write_action').map((block) => (block.kind === 'approval' ? { ...block, approvers: 2 } : block)) }
    const said = sectionText(render({ useCase: none }), 'Who approves')
    expect(said).toMatch(/^2 Approvers but you, one after the other, in the Portal\. Each run waits for that yes\. Approvers get a notice in Teams\./)
    expect(said).not.toContain('The writes after')
    expect(sectionText(render({ useCase: { ...none, plan: none.plan.map((block) => (block.kind === 'approval' ? { ...block, approvers: 1 } : block)) } }), 'Who approves')).toContain('Each run waits for that yes.')
  })

  it('says a step after a proposal asks only when a run proposes a change (the Fable review of W11b, minor 5)', () => {
    const proposed: UseCaseView = { ...AGENTS, plan: AGENTS.plan.filter((block) => block.kind !== 'write_action').map((block) => (block.kind === 'approval' ? { ...block, approvers: 2, only_when_proposed: true } : block)) }
    const said = sectionText(render({ useCase: proposed }), 'Who approves')
    expect(said).toMatch(/^2 Approvers but you, one after the other, in the Portal\. A run that proposes a change waits for that yes, and Approvers get a notice in Teams\. A run that proposes nothing isn’t asked and skips the steps after Yes\./)
    expect(said).not.toContain('Each run waits')
  })

  it('says from its deploy record how its version went live, and who turned approval off (walk 4, minor 12)', () => {
    expect(text(mainOf(render({ useCase: turnedOn as UseCaseView })))).toContain('Approved by Bob, and deployed to live.')
    const off = text(mainOf(render({ useCase: liveApprovalOff as UseCaseView })))
    expect(off).toContain('Deployed to live with approval off. Bob turned it off today, 10:30.')
    expect(off).not.toContain('Approved by')
    expect(text(mainOf(render())), 'a workflow with no record of its deploy says nothing of it').not.toMatch(/deployed to live|Deployed to live/)
  })

  it('says the watchlist’s tickets wait for approval only while its version has the step', () => {
    const removed: UseCaseView = { ...WATCHLIST, plan: WATCHLIST.plan.filter((block) => block.kind !== 'approval') }
    expect(sentenceOfHtml(render({ useCase: WATCHLIST }))).toContain(', after approval.')
    expect(sentenceOfHtml(render({ useCase: removed }))).not.toContain('after approval')
  })

  it('claims no approval at all for a workflow whose version has no Ask an Approver step (walk 4, major 1)', () => {
    const removed: UseCaseView = { ...AGENTS, plan: AGENTS.plan.filter((block) => block.kind !== 'approval') }
    const html = render({ useCase: removed })
    expect(mainOf(html)).not.toContain('>Who approves</h2>')
    expect(sentenceOfHtml(html)).toBe('Check langchain-ai/langgraph on GitHub for a new release when an Operator presses Run now. If there is one, create an upgrade ticket in Jira project MOCK.')
    expect(text(mainOf(html))).not.toMatch(/Waits for approval|Writes after approval|Ask an Approver/)
  })

  it('says the own-work rule once, in the section, under no heading of its own (W16h B6)', () => {
    const html = mainOf(render({ useCase: SCHEDULED }))
    expect(html).not.toContain('Who can’t approve')
    expect(sectionText(html, 'Who approves')).toContain('Nobody approves their own work. The workflow’s owner, whoever starts a run and whoever retries it can’t approve that run. A scheduled run starts as Carol.')
  })

  it('gives its schedule’s day and time, and its next run', () => {
    const html = render({ useCase: { ...AGENTS, next_run_at: '2026-11-09T01:00:00Z', schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice' } } })
    expect(whenOf(html)).toBe('Every Monday at 9:00 Singapore time (SGT). Set by Alice.'.replace(' Set by Alice.', ''))
    expect(nextOf(html)).toBe('Mon 9 Nov, 9:00')
  })

  it('for a London schedule, gives the next run in London time and says so, under When and in Recent runs', () => {
    const london: UseCaseView = { ...AGENTS, next_run_at: '2026-11-04T09:00:00Z', schedule: { day: 'every_day', at: '09:00', time_zone: 'Europe/London', owner_name: 'Alice' } }
    const html = render({ useCase: london })
    expect(whenOf(html)).toBe('Every day at 9:00 London time.')
    expect(nextOf(html)).toBe('Today, 9:00 London time')
    expect(text(mainOf(html))).toContain('No runs yet First run Today, 9:00 London time.')
  })

  it('for a London schedule, keeps each run’s start in Singapore time, as every time without a zone named is', () => {
    const london: UseCaseView = { ...AGENTS, next_run_at: '2026-11-04T09:00:00Z', schedule: { day: 'every_day', at: '09:00', time_zone: 'Europe/London', owner_name: 'Alice' } }
    const ran = { ...(done as RunView), use_case_id: london.use_case_id, started_at: '2026-11-03T09:00:00Z' }
    const html = render({ useCase: london, runs: [ran] })
    expect(nextOf(html)).toBe('Today, 9:00 London time')
    expect(text(mainOf(html))).toContain('Tue 3 Nov, 17:00 1 ticket created, approved by Bob Done')
  })

  it('for a zone the browser cannot read, names it from its id and gives the next run in Singapore time, saying so', () => {
    const build = formatterFactory.build
    const spy = vi.spyOn(formatterFactory, 'build').mockImplementation((zone) => {
      if (zone === 'Europe/Kyiv') throw new RangeError(`Invalid time zone specified: ${zone}`)
      return build(zone)
    })
    try {
      const html = render({ useCase: { ...AGENTS, next_run_at: '2026-11-04T07:00:00Z', schedule: { day: 'every_day', at: '09:00', time_zone: 'Europe/Kyiv', owner_name: 'Alice' } } })
      expect(whenOf(html)).toBe('Every day at 9:00 Kyiv time.')
      expect(nextOf(html)).toBe('Today, 15:00 Singapore time')
      expect(text(mainOf(html))).toContain('First run Today, 15:00 Singapore time.')
    } finally {
      spy.mockRestore()
    }
  })

  it('while paused, keeps its schedule under When and says Paused only for the next run', () => {
    const html = render({ useCase: { ...AGENTS, state: 'paused', next_run_at: null, schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice' } } })
    expect(whenOf(html)).toBe('Every Monday at 9:00 Singapore time (SGT).')
    expect(nextOf(html)).toBe('Paused')
  })

  it('while its schedule is held, keeps the schedule in the Schedule row and says for the next run why it is not running', () => {
    const removed = render({ useCase: { ...AGENTS, next_run_at: null, schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: 'owner_removed', held_words: ALICE_LEFT } } })
    const notOperator = render({
      useCase: { ...AGENTS, next_run_at: null, schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: 'owner_not_an_operator', held_words: ALICE_NOT_AN_OPERATOR } },
    })
    expect(whenOf(removed)).toBe('Every Monday at 9:00 Singapore time (SGT).')
    expect(nextOf(removed)).toBe('Not running: Alice is no longer on the People list. An Operator can take it over by saving the schedule.')
    expect(nextOf(notOperator)).toBe('Not running: Alice can no longer run workflows. An Operator can take it over by saving the schedule.')
  })

  it('while paused and held, says Paused only, as the Software page does', () => {
    const html = render({ useCase: { ...AGENTS, state: 'paused', next_run_at: null, schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: 'owner_removed' } } })
    expect(nextOf(html)).toBe('Paused')
    expect(text(mainOf(html))).not.toContain('Not running')
  })

  it('I7: gives an Operator Run now beside Pause as the one main button, with Delete left in the closed menu', () => {
    const html = render({ useCase: SCHEDULED })
    const row = buttons(html).filter((label) => ['Run now', 'Pause', 'More actions'].includes(label))
    expect(row, 'Run now leads, More actions is last').toEqual(['Run now', 'Pause', 'More actions'])
    expect(buttons(html)).not.toContain('Delete')
    expect(mainOf(html)).toMatch(/<button[^>]*class="[^"]*_primary_[^"]*"[^>]*>(<svg[\s\S]*?<\/svg>)?Run now<\/button>/)
    expect(mainOf(html).match(/_primary_/g), 'one primary action for the state').toHaveLength(1)
    expect(mainOf(html)).toMatch(/<button[^>]*aria-haspopup="menu"[^>]*aria-expanded="false"[^>]*>More actions/)
  })

  it('I7: gives an Approver who is not an Operator no Run now on a scheduled workflow either', () => {
    const html = render({ me: BOB, useCase: SCHEDULED })
    expect(buttons(html)).not.toContain('Run now')
  })

  it('gives an Operator a Change button, a link to the Home chat with this workflow’s card, before More actions and never the one primary action', () => {
    const html = render({ useCase: SCHEDULED })
    const link = new RegExp(`<a\\b[^>]*href="/\\?change=${SCHEDULED.use_case_id}"[^>]*>([\\s\\S]*?)</a>`).exec(mainOf(html))
    expect(text(link?.[1] ?? '')).toBe('Change')
    expect(link?.[0]).not.toMatch(/_primary_/)
    expect(mainOf(html).indexOf('href="/?change=')).toBeLessThan(mainOf(html).indexOf('More actions'))
  })

  it('offers no Change to an Approver, or for the Software watchlist, which has its own page for its schedule', () => {
    expect(mainOf(render({ me: BOB, useCase: SCHEDULED }))).not.toContain('?change=')
    expect(mainOf(render({ useCase: WATCHLIST }))).not.toContain('?change=')
  })

  it('makes Run now the one main button of a workflow with no schedule, first in the row, with Delete still last in the closed menu', () => {
    const html = render()
    const row = buttons(html).filter((label) => ['Run now', 'Pause', 'More actions'].includes(label))
    expect(row, 'Run now leads, More actions is last').toEqual(['Run now', 'Pause', 'More actions'])
    expect(buttons(html)).not.toContain('Delete')
    expect(mainOf(html)).toMatch(/<button[^>]*class="[^"]*_primary_[^"]*"[^>]*>(<svg[\s\S]*?<\/svg>)?Run now<\/button>/)
    expect(mainOf(html).match(/_primary_/g), 'one primary action for the state').toHaveLength(1)
  })

  it('keeps Run now quiet when the banner already holds the state’s main action', () => {
    const html = render({ last: { state: 'awaiting_approval', reason: null, stop: null, you_can_decide: true } })
    expect(buttons(html)).toContain('Run now')
    expect(mainOf(html).match(/_primary_/g), 'Review and decide is the one primary action').toHaveLength(1)
    expect(mainOf(html)).toMatch(/_primary_[^>]*>Review and decide/)
  })

  it('orders the page as the sketch does: the title row, the sentence, When, Who approves, Next run, the line, then Recent runs, with no banner and no Agents section', () => {
    const html = mainOf(render({ runs: [{ ...(done as RunView), use_case_id: 'uc_01JD0' }], useCase: { ...AGENTS, next_run_at: '2026-11-09T01:00:00Z', schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Carol', held: null } } }))
    const at = (needle: string) => html.indexOf(needle)
    const order = [at('<h1'), at('>Pause<'), at('sentence'), at('>When</h2>'), at('>Who approves</h2>'), at('>Next run</h2>'), at('Check release'), at('>Recent runs</h2>')]
    expect(order.every((place) => place >= 0)).toBe(true)
    expect(order).toEqual([...order].sort((a, b) => a - b))
    expect(html).not.toContain('Agents')
    expect(html).not.toMatch(/class="[^"]*_banner_/)
  })

  const SCHEDULED: UseCaseView = { ...AGENTS, next_run_at: '2026-11-09T01:00:00Z', schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Carol', starts_as: 'carol', held: null } }

  it('puts the change beside When, as the quiet link Change, or Set when there is none', () => {
    expect(buttons(render({ useCase: SCHEDULED }))).toContain('Change')
    expect(buttons(render())).toContain('Set')
  })

  it('says under When who set the schedule', () => {
    expect(sectionText(render({ useCase: SCHEDULED }), 'When')).toContain('Set by Carol.')
  })

  it('says a schedule nobody saved here was set in n8n, and offers no change to one made in n8n', () => {
    const inN8n = { ...SCHEDULED, schedule: { ...SCHEDULED.schedule!, owner_name: null } }
    expect(sectionText(render({ useCase: inN8n }), 'When')).toContain('Set in n8n.')
    expect(sectionText(render({ useCase: inN8n }), 'When')).not.toContain('null')
    expect(buttons(render({ useCase: { ...inN8n, made_in_n8n_by: 'carol' } }))).not.toContain('Change')
  })

  it('shows an Approver who is not an Operator neither control', () => {
    for (const useCase of [SCHEDULED, AGENTS]) expect(buttons(render({ me: BOB, useCase })).filter((label) => /when it runs/i.test(label))).toEqual([])
  })

  it('opens the editor in place of the row: a day, a time, Save and Cancel, and says the runs then count as the Operator’s work', () => {
    const html = renderEditor(SCHEDULED.schedule)
    expect(html).toContain('<option value="every_day">Every day</option>')
    expect(html).toContain('<option value="monday" selected="">Every Monday</option>')
    expect(html).toContain('type="time"')
    expect(text(html)).toContain('Save Cancel')
    expect(text(html)).toContain('Saving makes you the owner of this schedule. Its runs then count as your work, so you won’t be able to approve them.')
  })

  it('opens with no time chosen while the workflow has no schedule, so a time is never guessed', () => {
    expect(renderEditor(null)).toMatch(/<input[^>]*type="time"[^>]*value=""/)
    expect(renderEditor(SCHEDULED.schedule)).toContain('value="09:00"')
  })

  it('tells everyone a held schedule can be taken over by saving it', () => {
    const held: UseCaseView = { ...AGENTS, next_run_at: null, schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Carol', held: 'owner_removed', held_words: CAROL_LEFT } }
    for (const me of [ALICE, BOB]) {
      expect(nextOf(render({ me, useCase: held }))).toContain('An Operator can take it over by saving the schedule.')
    }
  })

  it('lets an Operator take a held schedule over from When: Change opens on it, the save carries the version read, and the saved view names them and its next run', async () => {
    const held: UseCaseView = { ...AGENTS, version: 3, next_run_at: null, schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Carol', held: 'owner_removed', held_words: CAROL_LEFT } }
    expect(buttons(render({ me: ALICE, useCase: held }))).toContain('Change')
    expect(buttons(render({ me: BOB, useCase: held })).filter((label) => /when it runs/i.test(label)), 'only an Operator can take it over').toEqual([])
    const taken: UseCaseView = { ...held, next_run_at: '2026-11-09T01:00:00Z', schedule: { ...held.schedule!, owner_name: 'Alice', held: null, held_words: null } }
    const sent: unknown[] = []
    const client = { PUT: (path: string, init: unknown) => (sent.push([path, init]), Promise.resolve({ data: taken, response: { ok: true, status: 200 } })) } as unknown as ApiClient

    await saveScheduleOptions(client, new QueryClient(), 'me', held.use_case_id).mutationFn({ day: 'monday', at: '09:00', expected_version: 3, expected_schedule: { day: 'monday', at: '09:00' } })

    expect(sent).toEqual([['/api/v1/use-cases/{use_case_id}/schedule', { params: { path: { use_case_id: held.use_case_id } }, body: { day: 'monday', at: '09:00', expected_version: 3, expected_schedule: { day: 'monday', at: '09:00' }, via: 'page' } }]])
    const after = render({ me: ALICE, useCase: taken })
    expect(sectionText(after, 'When')).toContain('Set by Alice.')
    expect(nextOf(after)).not.toContain('Not running')
  })

  it('gives an Approver who may approve and the recent runs, but no manage buttons', () => {
    const html = render({ me: BOB, runs: [{ ...(done as RunView), use_case_id: 'uc_01JD0' }] })
    expect(sectionText(html, 'Who approves')).toMatch(/^Any Approver but Alice, in the Portal\. The writes after the Ask an Approver step wait for that yes on each run\. Approvers get a notice in Teams\. Nobody approves their own work./)
    expect(text(mainOf(html))).toContain('Recent runs')
    expect(mainOf(html)).toContain('href="/runs/run_01JB8"')
    expect(buttons(html).filter((label) => /Run now|Pause|Resume|Delete|More actions/.test(label))).toEqual([])
  })

  it('is read only for an Approver, paused or not: one note names the Operators, and nothing is dead', () => {
    for (const state of ['on', 'paused'] as const) {
      const html = render({ me: BOB, useCase: { ...AGENTS, state }, last: {} })
      const main = text(mainOf(html))
      expect(main.match(/Only Operators change/g)).toHaveLength(1)
      expect(main).toContain('Only Operators change this workflow. Ask Alice or Carol.')
      expect(mainOf(html)).not.toMatch(/disabled=""|aria-disabled="true"/)
      expect(buttons(html).filter((label) => /Run now|Pause|Resume|Delete|More actions|Change|Set when|Turn/.test(label))).toEqual([])
    }
    expect(text(mainOf(render()))).not.toContain('Only Operators change')
  })

  it('while paused, offers Resume instead of Pause and Run now, and its next run reads Paused', () => {
    const html = render({ useCase: { ...AGENTS, state: 'paused' } })
    expect(buttons(html)).toContain('Resume')
    expect(buttons(html)).not.toContain('Pause')
    expect(buttons(html)).not.toContain('Run now')
    expect(nextOf(html)).toBe('Paused')
    expect(mainOf(html)).toMatch(/data-life="paused"[^>]*>.*Paused<\/span>/)
  })

  it('opens the run from the title row for someone who may not decide a waiting run, and decides for someone who may', () => {
    const waiting = { last: { state: 'awaiting_approval' as const, proposed: 1, tickets: true, you_can_decide: false, reason: null } }
    expect(mainOf(render({ ...waiting }))).toMatch(/<a[^>]*href="\/runs\/run_01JB9"[^>]*>Open the run<\/a>/)
    expect(mainOf(render({ me: BOB, useCase: AGENTS, last: { ...waiting.last, you_can_decide: true } }))).toMatch(/<a[^>]*>Review and decide<\/a>/)
  })

  it('shows a stopped last run, linking to it', () => {
    const html = render({ last: {}, runs: [{ ...(failed as RunView), use_case_id: 'uc_01JD0' }, { ...(done as RunView), use_case_id: 'uc_01JD0' }] })
    expect(mainOf(html)).toMatch(/data-tone="bad"[^>]*>.*Stopped<\/span>/)
    const first = /<li[^>]*data-run-id="([^"]+)"[^>]*data-state="([^"]+)"/.exec(html)
    expect([first?.[1], first?.[2]]).toEqual(['run_01JB9', 'failed'])
  })

  const recentOf = (html: string) => text(/<section[^>]*aria-labelledby[^>]*>\s*<h2[^>]*>Recent runs<\/h2>([\s\S]*?)<\/section>/.exec(mainOf(html))?.[0] ?? '')
  const noBanner = (html: string) => expect(mainOf(html), 'the state is said by the pill, the title row and Recent runs, not a banner as well').not.toMatch(/class="[^"]*_banner_/)

  it('for a stop, retryable or not, the one action is Open the run in the title row, as in the sketch, with no banner', () => {
    for (const retryable of [true, false]) {
      const html = render({ last: { retryable } })
      noBanner(html)
      expect(mainOf(html)).toMatch(/<a[^>]*href="\/runs\/run_01JB9"[^>]*>Open the run<\/a>/)
      expect(text(mainOf(html))).not.toMatch(/Retry the run|See why it stopped/)
    }
  })

  it('for a run n8n lost, keeps the pill Live, says Lost in Recent runs, and opens the run from the title row', () => {
    const html = render({ last: { state: 'lost', reason: null }, runs: [{ ...(failed as RunView), use_case_id: 'uc_01JD0', state: 'lost' } as RunView] })
    expect(mainOf(html)).toMatch(/data-life="on"[^>]*>.*Live<\/span>/)
    expect(mainOf(html)).not.toMatch(/Needs you<\/span>/)
    noBanner(html)
    expect(recentOf(html)).toContain('Lost')
    expect(mainOf(html)).toMatch(/<a[^>]*href="\/runs\/run_01JB9"[^>]*>Open the run<\/a>/)
    expect(text(mainOf(html))).not.toContain('On. Next run')
  })

  it('says a stop in the run’s own words in Recent runs, whatever the AI troubleshooter says', () => {
    const advice = { ...(troubleshooting as TroubleshootingOut), answers: { ...(troubleshooting as TroubleshootingOut).answers, what_happened: 'GitHub did not answer three times.' } }
    const html = render({ last: {}, runs: [{ ...(failed as RunView), use_case_id: 'uc_01JD0' }], advice })
    expect(recentOf(html)).toContain("GitHub didn’t answer")
    expect(text(mainOf(html))).not.toContain('GitHub did not answer')
    expect(text(mainOf(html))).not.toMatch(/write key/i)
  })

  it('gives an Approver the stop the same way, and lets them open the run', () => {
    const html = render({ me: BOB, last: {}, runs: [{ ...(failed as RunView), use_case_id: 'uc_01JD0' }] })
    noBanner(html)
    expect(mainOf(html)).toMatch(/<a[^>]*href="\/runs\/run_01JB9"[^>]*>Open the run<\/a>/)
    expect(text(mainOf(html))).not.toMatch(/See why it stopped|Retry the run/)
  })

  it('while paused, holds Resume in the title row as the one primary action and has no Pause', () => {
    const html = render({ useCase: { ...AGENTS, state: 'paused' } })
    expect(mainOf(html)).toMatch(/_primary_[^>]*>(<svg[\s\S]*?<\/svg>)?Resume<\/button>/)
    expect(buttons(html)).not.toContain('Pause')
    expect(text(mainOf(html)).match(/Resume/g)).toHaveLength(1)
    expect(text(mainOf(html))).not.toContain('Paused. It won’t run until you resume it.')
  })

  it('says what a version that needs a fix must have fixed, in the safety checker’s words, with no Explain', () => {
    const findings = ['Its failures do not go to the platform’s error workflow.', 'n8n does not keep its test runs.']
    const fix = { ...(versionedUseCase as UseCaseView), version: 1, grade: 'cant_run', findings } as UseCaseView
    for (const me of [ALICE, BOB]) {
      const main = mainOf(render({ me, useCase: fix }))
      const banner = /<div[^>]*data-tone="bad"[\s\S]*?<\/p><\/div>/.exec(main)?.[0] ?? ''
      expect(text(banner), me.id).toBe(`Needs a fix: ${findings.join(' ')} An Operator can change it through a sandbox copy.`)
      expect(banner, 'nothing to press: the findings say what to fix').not.toMatch(/<(?:a|button)\b/)
      expect(main, me.id).not.toContain('/explain')
      expect(text(main), me.id).not.toMatch(/\bExplain\b/)
    }
  })

  it('keeps Run now in More actions, never the main button, on a workflow with no schedule that needs a fix', () => {
    const fix = { ...AGENTS, version: 2, grade: 'cant_run', findings: ['n8n does not keep its test runs.'] } as UseCaseView
    expect(buttons(render({ useCase: fix }))).not.toContain('Run now')
    expect(mainOf(render({ useCase: fix }))).not.toMatch(/_primary_[^>]*>(<svg[\s\S]*?<\/svg>)?Run now/)
  })

  it('goes back to the list', () => {
    expect(mainOf(render())).toMatch(/<a[^>]*href="\/workflows"[^>]*>[\s\S]*Workflows<\/a>/)
  })

  it('keeps Workflows marked in the menu', () => {
    const current = [...render().matchAll(/<a\b[^>]*aria-current="page"[^>]*>/g)].map((m) => /href="([^"]*)"/.exec(m[0])?.[1])
    expect(new Set(current)).toEqual(new Set(['/workflows']))
  })
})

const CHANGED = { useCase: versionedUseCase as UseCaseView, versions: changed.versions as VersionView[] }
const UNDONE = { useCase: undoneUseCase as UseCaseView, versions: undone.versions as VersionView[] }
const versionsOf = (html: string) => text(/<h2[^>]*>Versions<\/h2>([\s\S]*?)<\/section>/.exec(mainOf(html))?.[1] ?? '')

describe('the Versions list', () => {
  it('is not shown while the workflow has one version', () => {
    expect(text(mainOf(render()))).not.toContain('Versions')
  })

  it('lists each version newest first, with when, who and what changed, as the prototype says it', () => {
    expect(versionsOf(render(CHANGED))).toBe(
      'Version 2, in use Today, 9:10. Alice changed when it runs from every weekday at 8:00 to every Monday at 8:00. ' +
        'Version 1 The version it was set up with.',
    )
  })

  it('names an Undo as a new version that undid the one before', () => {
    expect(versionsOf(render(UNDONE))).toMatch(/^Version 3, in use Today, 9:12\. Alice undid version 2, so it runs every weekday at 8:00 again\. Version 2 Today, 9:10\. Alice changed .* to every Monday at 8:00\. Version 1/)
  })

  it('only reads, for an Operator and an Approver alike: Undo is on the chat’s edit card, as in the prototype', () => {
    for (const me of [ALICE, BOB]) {
      const html = render({ ...UNDONE, me })
      expect(versionsOf(html)).toContain('Alice changed when it runs from every weekday at 8:00 to every Monday at 8:00.')
      expect(/<h2[^>]*>Versions<\/h2>[\s\S]*?<\/section>/.exec(mainOf(html))?.[0]).not.toMatch(/<button/)
      expect(buttons(html).filter((label) => label.startsWith('Undo'))).toEqual([])
    }
  })

  it('sits beside Recent runs, after it, with the buttons already up in the title row', () => {
    const html = mainOf(render(CHANGED))
    const order = ['>Pause<', 'Recent runs', '>Versions<'].map((needle) => html.indexOf(needle))
    expect(order.every((place) => place >= 0)).toBe(true)
    expect(order).toEqual([...order].sort((a, b) => a - b))
  })

  it('shows the schedule the newest version runs on under When', () => {
    expect(whenOf(render(UNDONE))).toBe('Every weekday at 8:00 Singapore time (SGT).')
  })
})

describe('the rest of the workflow page', () => {
  it('has no Details fold: Versions is in view for an Operator and an Approver, and nothing is left for it to hold', () => {
    for (const me of [ALICE, BOB]) {
      const html = render({ me, ...CHANGED })
      expect(mainOf(html), me.id).not.toContain('<summary>Details')
      expect(mainOf(html), me.id).toContain('>Versions</h2>')
    }
    expect(mainOf(render())).not.toContain('>Versions<')
  })

  it('reads Live on the page of an Operator whose work the run is not, with no state word for the stop, as in the list', () => {
    const words = text(mainOf(render({ last: { you_can_open: false } })))
    expect(words).toContain('Live')
    expect(words).not.toContain('last run stopped')
  })

  it('says the one approval rule where the page names who says yes', () => {
    expect(text(mainOf(render()))).toContain('Who approves Any Approver but you, in the Portal. The writes after the Ask an Approver step wait for that yes on each run. Approvers get a notice in Teams.')
  })
})

describe('no Explain on the workflow page', () => {
  it('has no Explain link or button, on the page or on any version, for an Operator or an Approver', () => {
    for (const me of [ALICE, BOB]) {
      for (const shown of [render({ me }), render({ ...CHANGED, me })]) {
        expect(mainOf(shown), me.id).not.toContain('/explain')
        expect(text(mainOf(shown)), me.id).not.toMatch(/\bExplain\b/)
      }
    }
  })
})

describe('the Software watchlist', () => {
  const watched = { ...(statuses as WatchlistView), use_case_id: WATCHLIST.use_case_id }
  const own = (extra: Partial<UseCaseView> = {}, me: Me = ALICE, path?: string) => render({ me, useCase: { ...WATCHLIST, ...extra }, watchlist: watched, path })

  it('has a workflow page like any other, with its name, one of the four states and the list of its software', () => {
    const html = own()
    expect(text(/<h1\b[^>]*>([\s\S]*?)<\/h1>/.exec(html)?.[1] ?? '')).toBe(WATCHLIST.name)
    expect(text(mainOf(html))).toContain('On')
    for (const row of watched.software) expect(text(mainOf(html))).toContain(row.name)
  })

  it('gives an Operator Run now and Pause as any workflow has them, and no Check now and no Delete', () => {
    const main = mainOf(own())
    expect(buttons(main)).toContain('Pause')
    expect(buttons(main)).toContain('Run now')
    expect(buttons(main)).not.toContain('Check now')
    expect(buttons(main)).not.toContain('Delete')
    expect(main).not.toContain('Delete workflow')
  })

  it('gives Run now the quiet look, since the list is the page and a waiting yes leads it', () => {
    expect(mainOf(own())).not.toMatch(/<button[^>]*primary[^>]*>(?:<svg[\s\S]*?<\/svg>)?\s*Run now/)
  })

  it('shows no Run now while the list is empty, and none for a paused watchlist or an Approver', () => {
    const empty = { ...watched, software: [] }
    expect(buttons(mainOf(render({ useCase: WATCHLIST, watchlist: empty })))).not.toContain('Run now')
    expect(buttons(mainOf(own({ state: 'paused' })))).not.toContain('Run now')
    expect(buttons(mainOf(own({}, BOB)))).not.toContain('Run now')
  })

  it('says a stopped check once: one Open the run, not a second from the list', () => {
    const stopped = { ...watched, last_check: { ...statuses.last_check, state: 'failed' as const, run_id: STOPPED.run_id } } as WatchlistView
    const html = render({ useCase: WATCHLIST, last: {}, watchlist: stopped })
    expect(text(mainOf(html)).match(/Open the run/g)).toHaveLength(1)
  })

  it('says it is moving to n8n once', () => {
    const html = render({ useCase: { ...WATCHLIST, moving_to_n8n: true } as UseCaseView, watchlist: { ...watched, moving_to_n8n: true } })
    expect(text(mainOf(html)).match(/Moving to n8n after this run\./g)).toHaveLength(1)
  })

  it('keeps the list in one column, with no empty half beside it', () => {
    expect(own()).not.toMatch(/class="[^"]*pair/)
  })

  it('gives an Operator Resume while it is paused, once', () => {
    const resumes = buttons(mainOf(own({ state: 'paused' }, ALICE))).filter((label) => label === 'Resume')
    expect(resumes).toHaveLength(1)
  })

  it('keeps adding and removing software on its page', () => {
    expect(text(mainOf(own()))).toContain('Add software')
    const row = watched.software[0]!
    expect(buttons(mainOf(own({}, ALICE, `/workflows/${WATCHLIST.use_case_id}?software=${row.id}`))).some((label) => label.startsWith('Remove from watchlist'))).toBe(true)
  })

  it('gives an Approver the list and no button', () => {
    const main = mainOf(own({}, BOB))
    expect(buttons(main)).not.toContain('Pause')
    expect(buttons(main)).not.toContain('Add software')
    expect(text(main)).toContain(watched.software[0]!.name)
  })
})

describe('a workflow that is not there', () => {
  it('says so and offers the list', () => {
    const html = render({ useCase: new ApiError(404, { detail: 'No such workflow' }), drafted: [] })
    expect(text(/<h1\b[^>]*>([\s\S]*?)<\/h1>/.exec(html)?.[1] ?? '')).toBe('Workflow not found')
    expect(mainOf(html)).toMatch(/<a[^>]*href="\/workflows"[^>]*>Go to Workflows<\/a>/)
  })

  it('offers Try again when the platform had a problem', () => {
    expect(text(mainOf(render({ useCase: new ApiError(503, null), drafted: [] }))), 'once no draft becomes it').toContain('Try again')
  })

  it('goes to the draft, not Workflow not found, at the address a drafted workflow’s Sticky Note in n8n links to before it is set up', () => {
    const gone = new ApiError(404, { detail: 'No such workflow' })
    const unsent: DraftedItemView = { drafted_id: 'dw_01', use_case_id: 'uc_dw01', name: 'Weekly LangGraph releases to Teams', state: 'draft', in_n8n: false, saved_at: '2026-11-04T06:24:00Z', sent_at: null }
    expect(text(mainOf(render({ useCase: gone, id: 'uc_dw01', drafted: [unsent] })))).not.toContain('Workflow not found')
    expect(text(mainOf(render({ useCase: gone, id: 'uc_dw01' }))), 'while the platform says whether a draft becomes it').not.toContain('Workflow not found')
    expect(text(mainOf(render({ useCase: gone, id: 'uc_dw01', drafted: [] })))).toContain('Workflow not found')
  })
})

describe('a draft tried on practice systems (ADR 0054)', () => {
  const DONE = (simulated as DraftedWorkflowView).simulation as SimulationView
  const DRAFT: UseCaseView = { ...AGENTS, state: 'draft' }

  it('shows its Check’s result on its page, for whoever reads it', () => {
    for (const me of [ALICE, BOB]) {
      const words = text(mainOf(render({ me, useCase: DRAFT, simulation: DONE })))
      expect(words).toContain('Practice run: 1 of 6 cases failed, 1 not tried.')
      if (me === ALICE) expect(words, 'one line says a test run comes first, the draft’s own').not.toContain('Turn on still runs the real test')
      if (me === ALICE) expect(words).toContain('A draft. Deploy to live runs a test run first, which writes nothing.')
    }
  })

  it('shows nothing of practice systems once the workflow is on, or when there is nothing to try', () => {
    expect(text(mainOf(render({ useCase: { ...AGENTS, state: 'on' }, simulation: DONE })))).not.toContain('practice systems')
    expect(text(mainOf(render({ useCase: DRAFT, simulation: null })))).not.toContain('practice systems')
  })
})

describe('the page as the sketch lays it out', () => {
  const SCHEDULED: UseCaseView = { ...AGENTS, next_run_at: '2026-11-09T01:00:00Z', schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Carol', held: null } }
  const at = (html: string, needle: string) => html.indexOf(needle)
  const DRAFT: UseCaseView = { ...AGENTS, state: 'draft' }

  it('puts Change and Pause in the title row, before the sentence, and has no row of buttons at the foot', () => {
    const html = mainOf(render({ useCase: SCHEDULED }))
    expect(at(html, 'href="/?change=')).toBeGreaterThan(at(html, '<h1'))
    for (const needle of ['href="/?change=', '>Pause<', 'More actions']) expect(at(html, needle), needle).toBeLessThan(at(html, 'sentence'))
    expect(html).not.toMatch(/class="[^"]*_actions_/)
  })

  it('has one state mark and no banner while the workflow is simply On, and no banner for a stop', () => {
    const on = mainOf(render({ useCase: SCHEDULED }))
    expect(on).not.toMatch(/class="[^"]*_banner_/)
    expect(text(on)).not.toContain('On. Next run')
    const stopped = render({ useCase: SCHEDULED, last: {} })
    expect(mainOf(stopped)).not.toMatch(/class="[^"]*_banner_/)
    expect(mainOf(stopped)).toMatch(/<a[^>]*href="\/runs\/run_01JB9"[^>]*>Open the run<\/a>/)
    expect(at(mainOf(stopped), 'Open the run')).toBeLessThan(at(mainOf(stopped), 'sentence'))
  })

  it('keeps the banner for a state the title row cannot say, such as a refused write', () => {
    const html = mainOf(render({ useCase: { ...SCHEDULED, move_refused: 'Not running. n8n did not take it yet.' } }))
    expect(html).toMatch(/class="[^"]*_banner_/)
  })

  it('puts Resume in the title row while paused, with no banner saying Paused twice', () => {
    const html = mainOf(render({ useCase: { ...AGENTS, state: 'paused' } }))
    expect(html).not.toMatch(/class="[^"]*_banner_/)
    expect(at(html, '>Resume<')).toBeLessThan(at(html, 'sentence'))
  })

  it('shows When, Who approves and Next run in one strip under the sentence, before the steps', () => {
    const html = mainOf(render({ useCase: SCHEDULED }))
    const order = ['sentence', '>When</h2>', '>Who approves</h2>', '>Next run</h2>', 'Check release'].map((needle) => at(html, needle))
    expect(order.every((place) => place >= 0)).toBe(true)
    expect(order).toEqual([...order].sort((a, b) => a - b))
    expect(sectionText(render({ useCase: SCHEDULED }), 'Next run')).toBe('Mon 9 Nov, 9:00')
    expect(sectionText(render({ useCase: SCHEDULED }), 'When')).not.toContain('Next run')
  })

  it('shows Recent runs and Versions side by side, with no Details fold and no Open button on a run', () => {
    const html = mainOf(render({ ...CHANGED, runs: [{ ...(done as RunView), use_case_id: CHANGED.useCase.use_case_id }] }))
    expect(html).not.toContain('<summary>Details')
    expect(at(html, '>Recent runs</h2>')).toBeLessThan(at(html, '>Versions</h2>'))
    expect(html).toMatch(/class="[^"]*_duo_[^"]*"[^>]*>\s*<section[\s\S]*>Recent runs<[\s\S]*>Versions</)
    expect(text(html)).not.toMatch(/Done Open/)
  })

  it('gives a draft no Test run before its deploy tested it, since Deploy to live tests it first, and keeps Change and More actions in the title row', () => {
    for (const last of [undefined, { test: true }]) {
      const html = mainOf(render({ useCase: DRAFT, ...(last ? { last } : {}) }))
      expect(text(html)).not.toMatch(/\bTest run\b(?! stopped| passed)/)
      for (const needle of ['href="/?change=', 'More actions']) expect(at(html, needle), needle).toBeLessThan(at(html, 'sentence'))
    }
  })

  it('offers the drafted workflow’s Deploy to live on a draft whose deploy’s test run failed, with why it stayed off', () => {
    const card = draftedTestFailed as DraftedWorkflowView
    const html = mainOf(render({ useCase: { ...DRAFT, drafted_id: card.drafted_id, test_run_refused: null }, card }))
    expect(html).toMatch(/_primary_[^>]*>Deploy to live<\/button>/)
    expect(text(html)).toMatch(/The test run stopped, so it never went live\./)
    expect(text(html)).not.toContain('A draft. Deploy to live runs a test run first')
    expect(html, 'Test run beside it while it may start (ADR 0061, amended 6 Dec 2026)').toMatch(/_secondary_[^>]*>Test run<\/button>/)
    const refused = 'Its last test was over 7 days ago. Deploy to live tests it again.'
    const old = mainOf(render({ useCase: { ...DRAFT, drafted_id: card.drafted_id, test_run_refused: refused }, card }))
    expect(old).not.toMatch(/>Test run<\/button>/)
    expect(text(old)).toContain(refused)
  })

  it('lets an Operator with n8n access change a draft whose test run stopped in the sandbox, from its page (W16h A1)', () => {
    const card = { ...(draftedTestFailed as DraftedWorkflowView), can_edit_in_n8n: true }
    const page = { ...DRAFT, drafted_id: card.drafted_id, test_run_refused: null }
    const html = mainOf(render({ useCase: page, card }))
    expect(buttons(html)).toEqual(expect.arrayContaining(['Test run', 'Edit in the sandbox', 'Deploy to live']))
    expect(buttons(html).indexOf('Edit in the sandbox')).toBeLessThan(buttons(html).indexOf('Deploy to live'))
    expect(text(html), 'a never-live draft has nothing to stay as (W16h B5)').not.toContain('stays as it was')
    expect(buttons(mainOf(render({ useCase: page, card: { ...card, can_edit_in_n8n: false } })))).not.toContain('Edit in the sandbox')

    const open = { ...card, can_edit_in_n8n: false, can_deploy: false, in_n8n: { by: 'alice', by_name: 'Alice', since: '2026-11-17T01:03:00Z', revision: card.revision, editor_url: 'http://sandbox.localhost:5690/workflow/wfSandboxCopy01' } }
    const editing = mainOf(render({ useCase: page, card: open }))
    expect(text(editing)).toContain('Open in the sandbox editor, with practice keys only.')
    expect(buttons(editing)).toEqual(expect.arrayContaining(['Done in the sandbox', 'Stop editing']))
    expect(buttons(editing)).not.toContain('Deploy to live')
    expect(buttons(editing)).not.toContain('Test run')

    const newer = { ...card, revision: card.revision + 1, moved_revision: card.revision, deploy: null, approval: null }
    const after = mainOf(render({ useCase: page, card: newer }))
    expect(text(after)).toContain(`Revision ${String(card.revision + 1)} is newer than this page. Deploy it from its card.`)
    expect(after).toMatch(new RegExp(`<a[^>]*href="/\\?drafted=${card.drafted_id}"[^>]*>Open the draft</a>`))
    expect(buttons(after)).not.toContain('Deploy to live')
    for (const shown of [editing, after]) expect(text(shown)).not.toContain('stays as it was')
  })

  it('shows a draft whose test run stopped as Draft alone, with no Test run mark and no Stopped banner', () => {
    const html = mainOf(render({ useCase: DRAFT, last: { test: true } }))
    expect(html).not.toMatch(/class="[^"]*_banner_/)
    expect(text(/<h1[\s\S]*?<p class="[^"]*sentence/.exec(html)?.[0] ?? '')).not.toContain('Test run Draft')
    expect(html.match(/data-life=/g)).toHaveLength(1)
  })
})

describe('the Change buttons and the Check on a draft', () => {
  const SCHEDULED: UseCaseView = { ...AGENTS, next_run_at: '2026-11-09T01:00:00Z', schedule: { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Carol', held: null } }
  const DRAFT: UseCaseView = { ...SCHEDULED, state: 'draft' }
  const DONE = (simulated as DraftedWorkflowView).simulation as SimulationView

  it('has one Change button, in the title row, and the When row’s is a quiet link named for the schedule', () => {
    const html = mainOf(render({ useCase: SCHEDULED }))
    expect(html.match(/>Change<\/a>/g)).toHaveLength(1)
    expect(buttons(html).filter((label) => label.startsWith('Change'))).toEqual(['Change'])
    expect(html).toMatch(/<button[^>]*aria-label="Change when it runs"[^>]*>Change<\/button>/)
    expect(html).not.toMatch(/_secondary_[^>]*>Change<\/button>/)
  })

  it('folds the cases that passed under the result and keeps a failed one in view', () => {
    const html = mainOf(render({ useCase: DRAFT, simulation: DONE }))
    const fold = /<details[^>]*>\s*<summary>Show cases<\/summary>([\s\S]*?)<\/details>/.exec(html)
    expect(fold).not.toBeNull()
    expect(text(fold?.[1] ?? '')).toContain('Passed')
    expect(text(fold?.[1] ?? '')).not.toContain('Failed')
    expect(text(html.replace(fold?.[0] ?? '', ''))).toContain('Failed')
  })
})

describe('what a reader without a test to press sees of a draft’s Check', () => {
  it('keeps the line that a test run still comes first, since the draft’s own line is not shown to them', () => {
    const words = text(mainOf(render({ me: BOB, useCase: { ...AGENTS, state: 'draft' }, simulation: (simulated as DraftedWorkflowView).simulation as SimulationView })))
    expect(words).toContain('Deploy to live tests it once more first. That test changes nothing.')
    expect(words).not.toContain('Turn on')
  })
})


const OFFER = canChange
const asOffer = (change: unknown, over: Partial<WorkflowChangeOut> = {}): WorkflowChangeOut => ({ ...OFFER, change: change as WorkflowChangeOut['change'], ...over })
const MAKE = 'Make a sandbox copy to change'
const OPEN_LIVE = 'Open in n8n editor'
const withN8n: Me = { ...ALICE, n8n_access: true }
const KEEPS = 'The live version keeps running until you deploy the copy.'

describe('the workflow page with a sandbox n8n', () => {
  it('offers Make a sandbox copy to change in place of Open in n8n, with the sketch’s line under it', () => {
    const html = render({ me: withN8n, change: OFFER })
    expect(buttons(html).map((b) => b.replace(/ \(opens in a new tab\)/, ''))).toContain(MAKE)
    expect(text(mainOf(html))).toContain(KEEPS)
    expect(text(mainOf(html))).not.toContain(OPEN_LIVE)
    expect(mainOf(html)).not.toContain('data-held')
  })

  it('says the live version keeps running only while the workflow is on', () => {
    for (const state of ['paused', 'changed_outside'] as const) {
      const html = render({ me: withN8n, change: OFFER, useCase: { ...AGENTS, state } })
      expect(buttons(html).map((b) => b.replace(/ \(opens in a new tab\)/, '')), state).toContain(MAKE)
      expect(text(mainOf(html)), state).not.toContain(KEEPS)
    }
  })

  it('offers Edit in the sandbox on a Planner-built draft, with no line about a live version (I1)', () => {
    const html = render({ me: withN8n, change: OFFER, useCase: { ...AGENTS, state: 'draft' } })
    const shown = buttons(html).map((b) => b.replace(/ \(opens in a new tab\)/, ''))
    expect(shown).toContain('Edit in the sandbox')
    expect(shown).not.toContain(MAKE)
    expect(text(mainOf(html))).not.toContain(KEEPS)
    expect(text(mainOf(html))).not.toContain('Turn it on first')
  })

  it('says nothing about a sandbox where there is none, and keeps the live Open in n8n for staff', () => {
    const html = render({ me: withN8n })
    expect(text(mainOf(html))).not.toMatch(/sandbox/i)
    expect(text(mainOf(html))).not.toContain(KEEPS)
  })

  it('draws no Open in n8n while the platform has not said whether there is a sandbox', () => {
    const html = render({ me: withN8n, change: null, path: undefined })
    expect(buttons(html).some((b) => b.startsWith('Open in n8n'))).toBe(false)
    expect(text(mainOf(html))).not.toContain(MAKE)
  })

  it('shows an open copy with Done in the sandbox as its one main button, Discard asking first, and no Deploy to live', () => {
    const html = render({ me: withN8n, change: asOffer(changeopen) })
    expect(text(mainOf(html))).toContain('Open in your sandbox copy. The live version keeps running until you deploy the copy.')
    const names = buttons(html).map((b) => b.replace(/ \(opens in a new tab\)/, ''))
    expect(names).toEqual(expect.arrayContaining(['Done in the sandbox', 'Discard', 'Edit in the sandbox']))
    expect(names).not.toContain('Deploy to live')
    expect(names).not.toContain(MAKE)
    expect(mainOf(html).match(/_primary_/g) ?? []).toHaveLength(1)
  })

  it('shows a copy being tried with Discard only, and says why it can’t be sent yet', () => {
    const html = render({ me: withN8n, change: asOffer(changereadback) })
    expect(text(mainOf(html))).toContain('Read back from the sandbox.')
    expect(text(mainOf(html))).toContain('Trying it on practice systems.')
    const names = buttons(html)
    expect(names).toContain('Discard')
    expect(names).not.toContain('Deploy to live')
    expect(names.some((b) => b.startsWith('Done'))).toBe(false)
  })

  it('shows a checked copy with Deploy to live as the one main button', () => {
    const html = render({ me: withN8n, change: asOffer(changechecked) })
    expect(text(mainOf(html))).toContain('Checked on practice systems. Deploy it to live when it’s ready.')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Deploy to live', 'Discard']))
    expect(mainOf(html).match(/_primary_/g) ?? []).toHaveLength(1)
  })

  it('shows a checked copy’s cases with their marks, and counts the one practice couldn’t try', () => {
    const shown = text(mainOf(render({ me: withN8n, change: asOffer(changechecked) })))
    expect(shown).toContain('Practice run: 4 of 5 cases passed, 1 not tried.')
    expect(shown).toContain('Deploy to live tests it once more first. That test changes nothing.')
  })

  it('I3: says what changed under the practice result, one line per change, before Deploy to live, in the Approver page’s words', () => {
    const html = mainOf(render({ me: withN8n, change: asOffer(changechecked) }))
    const shown = text(html)
    const lines = (changechecked as { changes: string[] }).changes
    expect(lines.length, 'the fixture has a change to show').toBeGreaterThan(0)
    expect(lines, 'the same words the Approver reads on the deploy approval page').toEqual(approverChange.change.changes)
    expect(shown).toContain('Practice run: 4 of 5 cases passed, 1 not tried.')
    for (const line of lines) {
      expect(shown).toContain(line)
      expect(shown.indexOf(line), line).toBeGreaterThan(shown.indexOf('Practice run: 4 of 5 cases passed, 1 not tried.'))
    }
    expect(html, 'a list named for screen readers, with no heading over the lines').toMatch(/<ul[^>]*aria-label="What changed"/)
    expect(html).not.toMatch(/<h[1-6][^>]*>\s*What changed/)
  })

  it('I3: says nothing of what changed while the copy is still open', () => {
    expect(text(mainOf(render({ me: withN8n, change: asOffer(changeopen) })))).not.toContain('Now runs')
  })

  it('leads a copy whose case failed on practice systems with what failed, shows its cases, and keeps Deploy to live (walk 11, major 3)', () => {
    const html = render({ me: withN8n, change: asOffer(changefailedpractice) })
    const shown = text(mainOf(html))
    const lead = 'Some practice cases failed.'
    expect(shown).toContain(lead)
    expect(shown).not.toContain('Deploy it to live when it’s ready')
    const at = (s: string) => shown.indexOf(s)
    expect(at(lead)).toBeLessThan(at('Practice run: 1 of 6 cases failed, 1 not tried.'))
    expect(at('Practice run: 1 of 6 cases failed, 1 not tried.')).toBeLessThan(at('Failed Source can’t be found'))
    expect(shown).toContain('A failed case doesn’t stop Deploy to live. You decide.')
    expect(buttons(html)).toContain('Deploy to live')
  })

  it('offers Fix it for me under a copy’s failed cases, while the platform offers it, and keeps Deploy to live the main button (I4)', () => {
    const html = render({ me: withN8n, change: asOffer(changefixoffered) })
    const shown = text(mainOf(html))
    const at = (s: string) => shown.indexOf(s)
    expect(at('Failed Source can’t be found')).toBeLessThan(at(changefixoffered.refinement.said))
    expect(shown).toContain('Nothing is written and nothing goes live. The fixed version is checked again and still needs Deploy to live.')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Deploy to live', 'Fix it for me']))
    expect(mainOf(html).match(/_primary_/g) ?? []).toHaveLength(1)
    expect(buttons(render({ me: withN8n, change: asOffer(changefailedpractice) }))).not.toContain('Fix it for me')
  })

  it('says Fix it for me isn’t turned on here under a copy’s failed cases, in place of the button, where it would be offered', () => {
    const off = { ...changefixoffered, refinement: { ...changefixoffered.refinement, state: 'off', said: 'Fix it for me isn’t turned on here.', can_start: false } }
    const html = render({ me: withN8n, change: asOffer(off) })
    const shown = text(mainOf(html))
    const at = (s: string) => shown.indexOf(s)
    expect(at('Failed Source can’t be found')).toBeLessThan(at('Fix it for me isn’t turned on here.'))
    expect(shown).not.toContain('Nothing is written and nothing goes live.')
    expect(buttons(html)).not.toContain('Fix it for me')
    expect(buttons(html)).toContain('Deploy to live')
  })

  it('says a fix is under way with each round, and offers no second press (I4)', () => {
    const html = render({ me: withN8n, change: asOffer(changefixing) })
    const shown = text(mainOf(html))
    expect(shown).toContain('Fixing it on practice systems.')
    expect(shown).toContain('Round 1: 4 of 6 cases passed.')
    expect(buttons(html)).not.toContain('Fix it for me')
  })

  it('says a change was fixed and checked again, with Deploy to live still to press (I4)', () => {
    const html = render({ me: withN8n, change: asOffer(changefixed) })
    const shown = text(mainOf(html))
    expect(shown).toContain(changefixed.refinement.said)
    expect(buttons(html)).toContain('Deploy to live')
    expect(buttons(html)).not.toContain('Fix it for me')
  })

  it('says why a copy can’t run, in the checker’s words, and that its maker edits it in the sandbox (walk 11, major 2)', () => {
    const html = render({ me: withN8n, change: asOffer(changeflagged) })
    const shown = text(mainOf(html))
    expect(shown).toContain(changeflagged.why_not_deploy)
    for (const finding of changeflagged.findings) expect(shown).toContain(finding)
    expect(shown).toContain('Edit in the sandbox to fix it.')
    expect(shown).not.toContain('Change it through a sandbox copy first')
    expect(buttons(html)).not.toContain('Deploy to live')
  })

  it('leads a copy that can’t run with why, said once, before Discard and its cases on practice systems (walk 12, minor 4)', () => {
    const shown = text(mainOf(render({ me: withN8n, change: asOffer(changeflagged) })))
    const reason = changeflagged.why_not_deploy
    expect(shown.split(reason)).toHaveLength(2)
    const at = (s: string) => shown.indexOf(s)
    expect(at(reason)).toBeLessThan(at('Discard'))
    expect(at('Practice run: 4 of 5 cases passed, 1 not tried.')).toBeGreaterThan(0)
    expect(at('Discard')).toBeLessThan(at('Practice run: 4 of 5 cases passed, 1 not tried.'))
  })

  it('says approval is off beside Deploy to live while the switch is off, and not while it is on', () => {
    const off = render({ me: withN8n, change: asOffer(changeapprovaloff) })
    expect(buttons(off)).toContain('Deploy to live')
    expect(text(mainOf(off))).toContain('Approval is off, so it goes live as soon as you deploy it.')
    expect(text(mainOf(render({ me: withN8n, change: asOffer(changechecked) })))).not.toContain('Approval is off')
  })

  it('shows no button, and the platform’s words, for a change that is going live with approval off', () => {
    const html = render({ me: withN8n, change: asOffer(changedeployingoff) })
    expect(text(mainOf(html))).toContain('Deploying to live with approval off.')
    expect(buttons(html)).not.toContain('Deploy to live')
    expect(text(mainOf(html))).not.toContain('Approval is off, so it goes live')
  })

  it('says why Deploy to live is not there for a checked copy that this person can’t deploy', () => {
    const cannot = { ...changechecked, can_deploy: false, why_not_deploy: 'Only an Operator can deploy this change.' }
    const html = render({ me: withN8n, change: asOffer(cannot) })
    expect(buttons(html)).not.toContain('Deploy to live')
    expect(text(mainOf(html))).toContain('Only an Operator can deploy this change.')
  })

  it('lists the checks before deploy for a copy that fails one, with Fix 1 check first and no Deploy to live', () => {
    const html = render({ me: withN8n, change: asOffer(changechecks) })
    expect(text(mainOf(html))).toContain('Checks before deploy')
    expect(text(mainOf(html))).toContain('Slack isn’t added yet, so the workflow can’t reach it.')
    expect(text(mainOf(html))).toContain('Fix 1 check first')
    expect(buttons(html)).toContain('Add Slack')
    expect(buttons(html)).not.toContain('Deploy to live')
    expect(text(mainOf(render({ me: withN8n, change: asOffer(changechecked) })))).not.toContain('Checks before deploy')
  })

  it('offers the sandbox copy on a place not found, where its line says so', () => {
    const missing = { state: 'not_found' as const, words: 'GitHub repository acme/gone not found.', system: 'GitHub', system_id: null, setting: null }
    const html = render({ me: withN8n, change: asOffer({ ...changechecks, checks: [missing] }) })
    const line = /<li[^>]*data-state="not_found"[^>]*>([\s\S]*?)<\/li>/.exec(mainOf(html))?.[1] ?? ''
    expect(text(line)).toContain('GitHub repository acme/gone not found.')
    expect(text(line), 'walk 4, minor 8: a missing repo had no way to fix it on its line').toContain('Edit in the sandbox')
  })

  it('shows a sent change waiting, with a link to what changed and no Make a sandbox copy', () => {
    const html = render({ me: withN8n, change: asOffer(changewaiting, { can_change: false, why_not: 'Waiting for approval.' }) })
    expect(text(mainOf(html))).toContain('Waiting for an Approver. Version 1 keeps running until an Approver says yes.')
    expect(mainOf(html)).toContain('href="/deploy-approvals/apr_01JCHANGERELEASE"')
    expect(text(mainOf(html))).toContain('See what changed')
    expect(buttons(html)).not.toContain(MAKE)
    expect(buttons(html)).not.toContain('Deploy to live')
    expect(mainOf(html)).not.toContain('data-held')
  })

  it('shows a declined change in the platform’s words, and offers a new copy', () => {
    const html = render({ me: withN8n, change: asOffer(changedeclined) })
    expect(text(mainOf(html))).toContain('Declined. Version 1 keeps running.')
    expect(buttons(html).some((b) => b.startsWith(MAKE))).toBe(true)
    expect(buttons(html)).not.toContain('Discard')
  })

  it('says nothing of a change that went live, and offers a new copy', () => {
    const html = render({ me: withN8n, change: asOffer(changelive) })
    expect(text(mainOf(html))).not.toContain('Version 2 is live.')
    expect(buttons(html).some((b) => b.startsWith(MAKE))).toBe(true)
  })

  it('names who has the copy when it is someone else’s, and draws no button to change it', () => {
    const theirs = { ...changeopen, can_done: false, can_discard: false, editor_url: null }
    const html = render({ me: withN8n, change: asOffer(theirs, { can_change: false, why_not: 'Carol is changing it in the sandbox since 09:03.' }) })
    expect(text(mainOf(html))).toContain('Carol is changing it in the sandbox since 09:03.')
    expect(text(mainOf(html))).not.toContain('Open in your sandbox copy')
    expect(buttons(html).filter((b) => b.startsWith(MAKE) || b === 'Discard' || b.startsWith('Done'))).toEqual([])
  })

  it('shows an Approver the waiting change, and no button to change it', () => {
    const html = render({ me: BOB, change: asOffer(changewaiting, { can_change: false, why_not: 'Waiting for approval.' }) })
    expect(text(mainOf(html))).toContain('Waiting for an Approver. Version 1 keeps running until an Approver says yes.')
    expect(buttons(html).filter((b) => b.startsWith(MAKE))).toEqual([])
  })
})

describe('a workflow changed outside the platform', () => {
  const DRIFTED: UseCaseView = { ...AGENTS, state: 'changed_outside', turned_off: 'changed_in_n8n', needs_you: 'fix', next_run_at: null, changed_outside: (changedOutside as UseCaseView).changed_outside ?? [] }
  const named = (html: string) => buttons(html).map((b) => b.replace(/ \(opens in a new tab\)/, ''))

  it('reads Paused in the bad tone, says what changed in n8n, and leads with Put back the approved version, the sandbox copy second', () => {
    const html = render({ me: withN8n, useCase: DRIFTED, change: OFFER })
    const words = text(mainOf(html))
    expect(words).toContain(`${CHANGED_OUTSIDE} In n8n: Now runs every day at 7:30. Deleted “Ask an Approver”. ${PUT_BACK_OR_SANDBOX}`)
    expect(mainOf(html)).toMatch(/data-life="changed_outside"[^>]*>Paused</)
    expect(named(html).filter((name) => name === PUT_BACK)).toHaveLength(1)
    expect(named(html).filter((name) => name === MAKE)).toHaveLength(1)
    expect(named(html).some((name) => name === 'Resume' || name === 'Run now' || name === 'Pause')).toBe(false)
    expect(words).not.toContain(KEEPS)
    expect(mainOf(html).match(/_primary_[^>]*>Put back the approved version</g) ?? []).toHaveLength(1)
    expect(mainOf(html).match(/_primary_/g) ?? [], 'Put back is the one main button').toHaveLength(1)
  })

  it('says the deployed version for a workflow deployed while approval was off', () => {
    const html = render({ me: withN8n, useCase: { ...DRIFTED, deployed_with_approval_off: true }, change: OFFER })
    expect(text(mainOf(html))).toContain('Put back the deployed version, or change it through a sandbox copy.')
    expect(named(html).filter((name) => name === 'Put back the deployed version')).toHaveLength(1)
    expect(named(html)).not.toContain(PUT_BACK)
    expect(text(mainOf(render({ me: BOB, useCase: { ...DRIFTED, deployed_with_approval_off: true }, change: OFFER })))).toContain('An Operator can put back the deployed version.')
  })

  it('offers Put back where there is no sandbox, and no way into n8n', () => {
    const html = render({ me: withN8n, useCase: DRIFTED })
    expect(text(mainOf(html))).toContain(PUT_BACK_TO_UNDO)
    expect(named(html)).toContain(PUT_BACK)
    expect(named(html)).not.toContain(MAKE)
    expect(named(html).some((name) => name.startsWith('Open in n8n'))).toBe(false)
  })

  it('shows an Approver who can put it back, and no button', () => {
    const html = render({ me: BOB, useCase: DRIFTED, change: OFFER })
    expect(text(mainOf(html))).toContain(AN_OPERATOR_PUTS_IT_BACK)
    expect(named(html)).not.toContain(PUT_BACK)
  })

  it('shows an Approver the mark and no button to change it', () => {
    const html = render({ me: BOB, useCase: DRIFTED, change: asOffer(null, { can_change: false, why_not: 'Only an Operator changes a workflow.' }) })
    expect(text(mainOf(html))).toContain(CHANGED_OUTSIDE)
    expect(named(html)).not.toContain(MAKE)
  })
})

describe('a workflow turned off because a system it uses moved (DG15b)', () => {
  const MOVED: UseCaseView = { ...AGENTS, state: 'changed_outside', turned_off: 'system_moved', needs_you: 'fix', next_run_at: null, changed_outside: ['Jira’s address or account changed.'] }
  const LINE = 'Jira: https://acme.atlassian.net as ops@acme.test, now https://acme-new.atlassian.net as ops@acme.test'
  const named = (html: string) => buttons(html).map((b) => b.replace(/ \(opens in a new tab\)/, ''))
  const links = (html: string) => [...mainOf(html).matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => [m[1], text(m[2] ?? '')])

  it('says what moved on one line for each system, and leads an Operator with Deploy to live again, never Put back', () => {
    const html = render({ me: ALICE, useCase: MOVED, again: againReady })
    const words = text(mainOf(html))
    expect(words).toContain('Jira’s address or account changed. Deploy to live again to turn it back on.')
    expect(words).toContain(LINE)
    expect(words).not.toContain(CHANGED_OUTSIDE)
    expect(named(html)).toContain('Deploy to live again')
    expect(named(html)).not.toContain(PUT_BACK)
    expect(mainOf(html).match(/_primary_/g) ?? [], 'it is the one main button').toHaveLength(1)
  })

  it('shows an Approver who is not an Operator the banner and the line, and no button', () => {
    const html = render({ me: BOB, useCase: MOVED, again: againReady })
    expect(text(mainOf(html))).toContain(LINE)
    expect(named(html)).not.toContain('Deploy to live again')
    expect(named(html)).not.toContain(PUT_BACK)
  })

  it('says why it waits, in the button’s place, and links to the approval', () => {
    const html = render({ me: ALICE, useCase: MOVED, again: againWaiting as DeployAgainView })
    expect(text(mainOf(html))).toContain('Waiting for an Approver. You can’t approve your own deploy.')
    expect(named(html)).not.toContain('Deploy to live again')
    expect(links(html)).toContainEqual(['/deploy-approvals/apr_01JPLANNERRELEASE', 'Open the approval'])
  })

  it('offers the button again after a test run that failed, and says why it never went live', () => {
    const html = render({ me: ALICE, useCase: MOVED, again: againTestFailed as DeployAgainView })
    expect(text(mainOf(html))).toContain('The test run stopped, so it never went live.')
    expect(named(html)).toContain('Deploy to live again')
  })

  it('names the way that works, with no button and no earlier decline, once a check refuses Deploy to live again (walk 7, S1-01)', () => {
    const REFUSED = 'It can’t go live again as it is. Jira project MOCK not found. Change it through a sandbox copy, then deploy the change to live.'
    const failed = againTestFailed as DeployAgainView
    const refused: DeployAgainView = { ...failed, can_deploy: false, why_not_deploy: REFUSED, deploy: { ...failed.deploy!, state: 'declined', words: 'Too risky as it is' } }
    const words = text(mainOf(render({ me: ALICE, useCase: MOVED, again: refused })))
    expect(words).toContain(`Jira’s address or account changed. ${REFUSED}`)
    expect(words).not.toMatch(/Deploy to live again|Declined/)
  })

  it('keeps Put back for a change made in n8n, where no system moved', () => {
    const html = render({ me: ALICE, useCase: { ...MOVED, changed_outside: ['Now runs every day at 7:30.'] }, again: againNothingMoved })
    expect(named(html)).toContain(PUT_BACK)
    expect(named(html)).not.toContain('Deploy to live again')
    expect(text(mainOf(html))).toContain(CHANGED_OUTSIDE)
  })
})

describe('the platform’s own word on whether a sandbox n8n is linked', () => {
  it('never offers the live workflow in the platform’s own n8n, with a sandbox n8n or without one (ADR 0058, decision 5)', () => {
    const live = { useCase: turnedOn as UseCaseView, n8n: freeInN8n as UseCaseN8nView, me: withN8n }
    expect(text(mainOf(render(live)))).not.toContain(OPEN_LIVE)
    const html = render({ ...live, change: asOffer(null, { can_change: false, why_not: 'Only an Operator changes a workflow.' }) })
    expect(text(mainOf(html))).not.toContain(OPEN_LIVE)
  })
})
