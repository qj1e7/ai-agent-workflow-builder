import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import bobSetUp from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import bobAgain from '../../../../contracts/fixtures/builder/deploy-approval.again.bob.json'
import bobChange from '../../../../contracts/fixtures/builder/deploy-approval.change.bob.json'
import draftUseCase from '../../../../contracts/fixtures/builder/use-case.draft.json'
import { ApiProvider } from '../../api/context'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { DeployApprovalView, ExplainTouch, SimulationView, UseCaseView } from '../../api/types'
import { DeployApproval, deployApprovalPill } from './DeployApprovalPage'

/**
 * Walkthrough 2, E-13 and G-04: after the yes, Bob's set-up approval said "Set up as a draft." once the workflow was on, and his
 * change approval's pill said "Back on" while the workflow was paused. The page keeps what the approval decided, and says where the
 * workflow stands now from the workflow itself.
 */
const scope = createDevSession(null).cacheScope()
const WORKFLOW = 'uc_01JDRAFTRELEASE'
const workflow = (state: UseCaseView['state']): UseCaseView => ({ ...(draftUseCase as UseCaseView), use_case_id: WORKFLOW, name: 'Release check', state, needs_you: null })

function draw(view: DeployApprovalView, now: UseCaseView | null): string {
  const queryClient = new QueryClient()
  if (now) queryClient.setQueryData(keys.useCase(scope, now.use_case_id), now)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <DeployApproval view={view} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

const deployAt = (state: NonNullable<DeployApprovalView['deploy']>['state'], over: Partial<NonNullable<DeployApprovalView['deploy']>> = {}): DeployApprovalView => ({
  ...(bobSetUp as DeployApprovalView),
  approval: { ...(bobSetUp as DeployApprovalView).approval, status: 'approved', approved_by: ['Bob'], decided_by: 'Bob' },
  you_can_decide: false,
  deploy: { ...(bobSetUp as DeployApprovalView).deploy!, state, approved_by: 'Bob', use_case_id: WORKFLOW, ...over },
})
const SET_UP = deployAt('on')
const CHANGE_LIVE: DeployApprovalView = {
  ...(bobChange as DeployApprovalView),
  approval: { ...(bobChange as DeployApprovalView).approval, status: 'approved', approved_by: ['Bob'], decided_by: 'Bob' },
  you_can_decide: false,
  after_yes: { state: 'live', words: 'Version 2 is live.' },
}

const ONCE_APPROVED = 'Once it’s approved, it’s tested once more before it goes live. That test changes nothing.'

describe('a deploy approval that waits (walk, 12 Dec 2026)', () => {
  const failed = { kind: 'happy_path', verdict: 'failed', expected: 'It reaches the approval step.', happened: 'It stopped.', note: null } as const
  const simulation: SimulationView = { state: 'done', started_at: null, case_seconds: 60, tried: 1, passed: 0, cases: [failed], not_tried: [], said: null, can_try_again: false }

  it('says the last test comes after the yes, since Deploy to live was pressed already', () => {
    const words = text(draw({ ...(bobSetUp as DeployApprovalView), simulation }, null))
    expect(words).toContain(ONCE_APPROVED)
    expect(words).not.toContain('Deploy to live tests it once more first.')
    expect(words).toContain('You decide.')
  })

  it('tells the sender who can’t decide it nothing about deciding', () => {
    const carol = { ...(bobSetUp as DeployApprovalView), simulation, you_can_decide: false, why_not: 'Waiting for an Approver. You sent it, and only an Approver can decide it.' }
    const words = text(draw(carol, null))
    expect(words).toContain(ONCE_APPROVED)
    expect(words).not.toContain('You decide.')
    expect(words).toContain('You sent it, and only an Approver can decide it.')
  })
})

describe('when the request ends (ADR 0076)', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-18T10:00:00+08:00'))
  })
  afterEach(() => void vi.useRealTimers())
  const ends = { ...(bobSetUp as DeployApprovalView), approval: { ...(bobSetUp as DeployApprovalView).approval, expires_at: '2026-11-20T01:00:00Z' } }
  const LINE = 'Ends Friday at 9:00. If nobody answers, nothing goes live.'

  it('says it to the Approver who decides and to the person who sent it', () => {
    expect(text(draw(ends, null))).toContain(LINE)
    expect(text(draw({ ...ends, you_can_decide: false, why_not: 'Waiting for an Approver.' }, null))).toContain(`Waiting for an Approver. ${LINE}`)
  })

  it('keeps who was reminded and when, under the end', () => {
    const reminded = [{ at: '2026-11-18T01:30:00Z', said: 'Reminded Bob. Asked Dan, the backup.' }]
    expect(text(draw({ ...ends, approval: { ...ends.approval, reminded } }, null))).toContain(`${LINE} Today, 9:30: Reminded Bob. Asked Dan, the backup.`)
  })

  it('says nothing about an end once it is decided', () => {
    expect(text(draw({ ...deployAt('on'), approval: { ...deployAt('on').approval, expires_at: '2026-11-20T01:00:00Z' } }, null))).not.toContain('Ends')
  })
})

describe('a deploy approval after the yes', () => {
  it('no longer says what Deploy to live will do, once Bob decided (12 Dec walk)', () => {
    const passed = { kind: 'happy_path', verdict: 'passed', expected: 'It reaches the approval step.', happened: 'It reached the approval step.', note: null } as const
    const simulation: SimulationView = { state: 'done', started_at: null, case_seconds: 60, tried: 1, passed: 1, cases: [passed], not_tried: [], said: null, can_try_again: false }
    const waiting = text(draw({ ...(bobSetUp as DeployApprovalView), simulation }, null))
    expect(waiting).toContain(ONCE_APPROVED)
    const decided = text(draw({ ...SET_UP, simulation }, workflow('on')))
    expect(decided).toContain('Checked on practice copies: the case passed')
    expect(decided).not.toContain('Deploy to live tests it once more first.')
  })

  it('says who approved it and that it is on, then where the workflow stands now, from the workflow itself', () => {
    const words = text(draw(SET_UP, workflow('on')))
    expect(words).toContain('Approved by Bob, and deployed to live. The check passed, so it’s live.')
    expect(words).toContain('Now Live')
  })

  it('says where it is paused when it was paused since', () => {
    expect(text(draw(SET_UP, workflow('paused')))).toContain('Now Paused')
  })

  it('says it is being deployed while the platform moves it, with no way to a workflow yet', () => {
    const words = text(draw(deployAt('moved', { use_case_id: null }), null))
    expect(words).toContain('It’s being deployed to live now.')
    expect(words).not.toContain('Open it')
  })

  it('says why a test run that failed left it off, and that nothing went live', () => {
    const words = text(draw(deployAt('test_failed', { words: 'The test run stopped, so it never went live.', use_case_id: null }), null))
    expect(words).toContain('The test run stopped, so it never went live.')
  })

  it('says when it went live with approval off', () => {
    const view = deployAt('on', { approval: 'off', approved_by: null, approval_off_by: 'Bob' })
    expect(text(draw(view, workflow('on')))).toContain('Deployed to live with approval off. The check passed, so it’s live.')
  })
})

describe('the deploy approval page an Approver reads', () => {
  const view = bobSetUp as DeployApprovalView
  const shown = text(draw(view, null))

  it('is headed by whose draft it is, with the badge alone saying it needs the Approver’s yes (I2)', () => {
    expect(shown).toContain('Deploy to live, from Carol’s draft')
    expect(shown).not.toContain('sent by')
    expect(shown.match(/needs your approval/gi)).toHaveLength(1)
    expect(shown).not.toContain('This needs your approval to go live.')
  })

  it('names the draft’s maker, and who sent it when someone else pressed Deploy to live (walk, 12 Dec 2026)', () => {
    const sentByAlice = { ...view, made_by: 'Carol', approval: { ...view.approval, sent_by: 'Alice' } }
    const heading = text(draw(sentByAlice, null))
    expect(heading).toContain('Deploy to live, from Carol’s draft, sent by Alice')
    expect(heading).not.toContain('Alice’s draft')
  })

  it('I2: leads with When, Does and Changes in the report’s own words, then the two ticks, then the decision, the rest folded under Details', () => {
    const html = draw(view, null)
    const rows = /<dl[^>]*>([\s\S]*?)<\/dl>/.exec(html)?.[1] ?? ''
    expect([...rows.matchAll(/<dt[^>]*>(.*?)<\/dt>/g)].map((row) => text(row[1] ?? ''))).toEqual(['When', 'Does', 'Changes'])
    expect(text(rows)).toBe('When Every Monday at 9:00 Does Reads releases of GitHub repo “langchain-ai/langgraph” . Changes Can create Jira tickets in “MOCK” , each after approval. Nothing else.')
    expect(shown.indexOf('Nothing looks risky.')).toBeGreaterThan(shown.indexOf('Nothing else.'))
    expect(shown.indexOf('Approve and deploy')).toBeGreaterThan(shown.indexOf('Nothing looks risky.'))
    expect(shown.indexOf('Details')).toBeGreaterThan(shown.indexOf('Approve and deploy'))
    expect(shown.indexOf('What it reads and changes')).toBeGreaterThan(shown.indexOf('Details'))
    expect(shown.indexOf('Settings')).toBeGreaterThan(shown.indexOf('Details'))
    expect(shown.indexOf('What the platform added and checked')).toBeGreaterThan(shown.indexOf('Details'))
  })

  it('draws the boxes What it does, Checks, Details in reading order, with the back link and the kind line under the title, and never the AI’s words as the rows', () => {
    const html = draw(view, null)
    const above = html.slice(0, html.indexOf('Details'))
    expect([...above.matchAll(/<h2[^>]*>(.*?)<\/h2>/g)].map((h) => h[1])).toEqual(['What it does', 'Checks'])
    expect(html.indexOf('>Workflows<')).toBeLessThan(html.indexOf('<h1'))
    expect(html.indexOf('<h1')).toBeLessThan(html.indexOf('Deploy to live, from Carol’s draft'))
    expect(html.indexOf('Deploy to live, from Carol’s draft')).toBeLessThan(html.indexOf('What it does'))
    expect(html).toMatch(/<h1[^>]*>[^<]*<\/h1><span[^>]*data-draft-pill/)
    expect(text(draw({ ...view, report: { ...view.report, reworded: 'Something the model said.' } }, null))).not.toContain('Something the model said.')
  })

  it('I2: says who approves and that a write a step guards waits on each run in Details, never as one of the risks (W16h A3)', () => {
    const html = draw(bobSetUp as DeployApprovalView, null)
    const lists = [...html.matchAll(/<ul[\s\S]*?<\/ul>/g)].map((list) => text(list[0]))
    expect(lists.some((list) => list.includes('waits for an Approver'))).toBe(false)
    const said = text(html)
    expect(said.indexOf('“Make the ticket” waits for an Approver on each run.')).toBeGreaterThan(said.indexOf('Details'))
  })

  it('I2: shows Carol, who sent it, no Approve and says why', () => {
    const carol = text(draw({ ...view, you_can_decide: false, why_not: 'You can’t approve your own draft.' }, null))
    expect(carol).not.toContain('Approve and deploy')
    expect(carol).toContain('You can’t approve your own draft.')
    expect(carol).toContain('When Every Monday at 9:00')
  })

  it('never shows a service address, an account or a key renewal, whatever the record holds', () => {
    const practice: DeployApprovalView = {
      ...view,
      systems: [
        { system: 'Jira', address: 'http://platform-api:8000/practice-jira', account: 'ops3@example.test', renewed_by: 'Alice', renewed_at: '2026-12-04T09:24:00Z', practice: true },
        { system: 'GitHub', address: 'https://api.github.com', account: null, practice: false },
      ],
    }
    const said = text(draw(practice, null))
    for (const never of ['http', 'platform-api', 'example.test', 'Key renewed', 'renewed by']) expect(said).not.toContain(never)
    expect(said).toContain('Jira A practice copy, not your real Jira.')
  })

  it('says where a Tell posts in the words of ADR 0063 section 4, once for its three places', () => {
    const tell = (system: string, said: string) => ({ system, address: 'flow:aaaaaaaaaaaaaaaa', account: null, practice: false, said })
    const through: DeployApprovalView = { ...view, systems: [tell('Teams', 'Teams, through flow …a1b2'), tell('Teams and email', 'Teams, through flow …a1b2')] }
    const said = text(draw(through, null))
    expect(said.split('Teams, through flow …a1b2').length - 1).toBe(1)
    expect(said).not.toContain('flow:aaaa')
    const none: DeployApprovalView = { ...view, systems: [tell('email', 'Teams isn’t connected. Once it is, posts go out with no new approval.')] }
    expect(text(draw(none, null))).toContain('Teams isn’t connected. Once it is, posts go out with no new approval.')
  })

  it('says a system with no address is not connected, never an empty address', () => {
    const unset: DeployApprovalView = { ...view, systems: [{ system: 'Slack', address: null, account: 'bot', practice: false }] }
    expect(text(draw(unset, null))).toContain('Slack Not connected yet.')
  })

  describe('a system it posts to that is not connected', () => {
    const base = bobSetUp as DeployApprovalView
    const posts: ExplainTouch = { action: 'posts', system: 'Teams', place: null, block: 'Tell Teams channel', phrase: [{ text: 'would tell the team', quoted: false }], key: null, not_connected: true }
    const teamsOff: DeployApprovalView = { ...base, report: { ...base.report, risky: 1, touches: [...base.report.touches, posts] } }
    const said = text(draw(teamsOff, null))

    it('leads the page as a warning, before the rows', () => {
      expect(said).toContain('Teams isn’t connected, so it won’t post anything yet.')
      expect(said.indexOf('Teams isn’t connected')).toBeLessThan(said.indexOf('When Every Monday'))
      expect(draw(teamsOff, null)).toContain('role="note"')
    })

    it('leads with the rows built from the blocks, not the long In short', () => {
      expect(said).toContain('Reads releases of GitHub repo')
      expect(said).not.toContain('Every Monday at 9:00, it')
    })

    it('counts as a risk, and so never reads Nothing looks risky', () => {
      expect(said).toContain('1 thing looks risky. Posts nothing yet')
      expect(said).not.toContain('Nothing looks risky.')
    })

    it('adds to the notes the report already lists', () => {
      const flagged: DeployApprovalView = { ...teamsOff, report: { ...teamsOff.report, risky: 2, flags: [{ rule: 'operation_off', block: 'Block', what: 'Does something', why: 'Because.', clears: 'note', takes: '' }] } }
      expect(text(draw(flagged, null))).toContain('2 things look risky.')
    })

    it('says nothing of it when every system is connected', () => {
      expect(text(draw(base, null))).not.toContain('isn’t connected')
    })
  })

  it('says the names of blocks as quoted bold text, with no grey chip', () => {
    const html = draw(view, null)
    expect(html).toContain('“')
    expect(html).not.toMatch(/class="[^"]*quoted_/)
  })

  describe('What looks risky', () => {
    const note = (block: string, what: string) => ({ rule: 'operation_off', block, what, why: 'n8n’s own blocks don’t ask for approval on each run.', clears: 'note', takes: '' }) as const
    const withNotes = (count: number): DeployApprovalView => {
      const base = bobSetUp as DeployApprovalView
      return { ...base, report: { ...base.report, risky: count, flags: Array.from({ length: count }, (_, at) => note(`Block ${String(at)}`, `Does something ${String(at)}`)) } }
    }
    const risky = (view: DeployApprovalView) => text(/<section[^>]*aria-label="What looks risky"[\s\S]*?<\/section>/.exec(draw(view, null))?.[0] ?? '')

    it.each([
      [0, 'Nothing looks risky.'],
      [1, '1 thing looks risky. Does something 0 In “Block 0” . n8n’s own blocks don’t ask for approval on each run.'],
    ])('with %i risk notes reads the count, then each note’s what, where and why, and nothing about clearing it', (count, said) => {
      expect(risky(withNotes(count))).toBe(said)
    })

    it('counts three and lists three', () => {
      const said = risky(withNotes(3))
      expect(said.startsWith('3 things look risky.')).toBe(true)
      for (const at of [0, 1, 2]) expect(said).toContain(`Does something ${String(at)} In “Block ${String(at)}” .`)
    })
  })

  it('says when some paths skip the Ask an Approver step', () => {
    const skipping: DeployApprovalView = { ...view, writes: [{ block: 'Make the ticket', asked: false, words: 'skips the Ask an Approver step on some paths' }] }
    expect(text(draw(skipping, null))).toContain('“Make the ticket” skips the Ask an Approver step on some paths.')
  })

  it('walk 8: shows the Approver the practice cases the Operator saw, and the Ask an Approver step with who approves', () => {
    const failedCase = { kind: 'happy_path', verdict: 'failed', expected: 'It reaches the approval step.', happened: 'It ended with nothing new.', note: null } as const
    const withCases: DeployApprovalView = {
      ...view,
      approvers: 2,
      simulation: { state: 'done', started_at: null, case_seconds: 60, tried: 1, passed: 0, cases: [failedCase], not_tried: [], said: null, can_try_again: false },
    }
    const said = text(draw(withCases, null))
    expect(said).toContain('Checked on practice copies: 1 of 1 case failed')
    expect(said).toContain('Failed Normal run')
    expect(said).toContain('A failed case doesn’t stop it. You decide.')
    expect(said).toContain('Who approves each run')
    expect(said).toContain('2 Approvers but Carol, one after the other, in the Portal.')
    expect(said.indexOf('Checked on practice copies')).toBeLessThan(said.indexOf('What it reads and changes'))
  })

  describe('#418 review: the practice line’s tick means every case passed, nothing less', () => {
    const passedCase = { kind: 'happy_path', verdict: 'passed', expected: 'It reaches the approval step.', happened: 'It reached the approval step.', note: null } as const
    const untriedCase = { kind: 'approver_says_no', verdict: 'not_tried', expected: 'It ends as Declined.', happened: 'This case couldn’t be tried.', note: null } as const
    const practice = (tried: number, passed: number, cases: SimulationView['cases']): string =>
      draw({ ...view, simulation: { state: 'done', started_at: null, case_seconds: 60, tried, passed, cases, not_tried: [], said: null, can_try_again: false } }, null)
    // The tick folds the cases under "See cases"; any other result shows its line and the cases plainly.
    const ticked = (html: string) => html.includes('See cases')

    it('ticks a run where every case passed', () => {
      const html = practice(2, 2, [passedCase, { ...passedCase, kind: 'approver_says_no' }])
      expect(text(html)).toContain('Checked on practice copies: all 2 cases passed')
      expect(ticked(html)).toBe(true)
    })

    it('never ticks a run where no case could be tried', () => {
      const html = practice(0, 0, [untriedCase])
      expect(text(html)).toContain('Checked on practice copies: no case could be tried.')
      expect(ticked(html)).toBe(false)
    })

    // The platform's `tried` leaves out the cases no block could play (simulation_views.py), so 5 of 5 can still miss one.
    it('never ticks a run where every case tried passed and one wasn’t tried, and counts that one', () => {
      const cases = [...Array.from({ length: 5 }, (_, n) => ({ ...passedCase, expected: `Case ${String(n)}.` })), untriedCase]
      const html = practice(5, 5, cases)
      expect(text(html)).toContain('Checked on practice copies: 5 of 6 cases passed, 1 not tried')
      expect(ticked(html)).toBe(false)
      expect(text(html), 'the case is in view, not folded away').toContain('Not tried An Approver says no This case couldn’t be tried.')
    })

    it('walk 12 Dec: never ticks a run where every case passed but a step never ran, and leads with that step', () => {
      const cases = [passedCase, { ...passedCase, kind: 'approver_says_no' as const }]
      const html = draw({ ...view, simulation: { state: 'done', started_at: null, case_seconds: 60, tried: 2, passed: 2, cases, not_tried: [{ block: 'Tell the team', why: 'No case reached it.' }], said: null, can_try_again: false } }, null)
      expect(text(html)).toContain('Not every step was tried: “Tell the team” never ran. Checked on practice copies: all 2 cases passed.')
      expect(text(html)).toContain('Practice didn’t run “Tell the team”. No case reached it.')
      expect(ticked(html)).toBe(false)
    })

    it('counts a case not tried beside one that failed', () => {
      const html = practice(1, 0, [{ ...passedCase, verdict: 'failed' }, untriedCase])
      expect(text(html)).toContain('Checked on practice copies: 1 of 2 cases failed, 1 not tried')
      expect(ticked(html)).toBe(false)
    })
  })

  it('W12a: says a step after a proposal asks only when a run proposes a change, as the workflow page does', () => {
    const said = text(draw({ ...view, approvers: 1, asks_on_each_run: false }, null))
    expect(said).toContain('Who approves changes')
    expect(said).not.toContain('Who approves each run')
    expect(said).toContain('Any Approver but Carol, in the Portal. A run that proposes a change waits for that yes, and Approvers get a notice in Teams. A run that proposes nothing isn’t asked and skips the steps after Yes.')
  })

  it.each([true, false])('ADR 0070: never promises an Approver on each run where the step asks only above a number (asks on each run: %s)', (asks_on_each_run) => {
    const note = 'At 20 or fewer, a run may go on with nobody asked.'
    const said = text(draw({ ...view, approvers: 1, asks_on_each_run, asks_above: 20, asks_note: note }, null))
    expect(said).toContain(`Who approves above 20 records Any Approver but Carol, in the Portal. ${note}`)
    expect(said).not.toContain('Who approves each run')
    expect(said).not.toContain('A run that proposes a change waits for that yes')
  })

  it('ADR 0070: has a row Asks an Approver in What it does, in the platform’s own numbers, as the sketch draws it', () => {
    const said = text(draw({ ...view, approvers: 1, asks_above: 20, asks_note: 'At 20 or fewer, nobody is asked.' }, null))
    expect(said).toContain('Asks an Approver Above 20 records. At 20 or fewer, nobody is asked.')
    const one = text(draw({ ...view, approvers: 1, asks_above: 1, asks_note: 'At 1 or fewer, nobody is asked.' }, null))
    expect(one).toContain('Asks an Approver Above 1 record. At 1 or fewer, nobody is asked.')
    expect(text(draw({ ...view, approvers: 1, asks_above: null }, null))).not.toContain('Asks an Approver Above')
  })

  it('ADR 0070: says why a number isn’t used, beside a step that asks on each run', () => {
    const note = 'The step’s number isn’t used, because “Split Out” could add to the items or change them.'
    const said = text(draw({ ...view, approvers: 1, asks_above: null, asks_note: note }, null))
    expect(said).toContain(`Who approves each run Any Approver but Carol, in the Portal. ${note}`)
  })

  it('ADR 0070: says one record as one', () => {
    expect(text(draw({ ...view, approvers: 1, asks_above: 1 }, null))).toContain('Who approves above 1 record Any Approver')
  })

  it('walk 8: says nothing of cases or an Ask step when the platform sent none', () => {
    const said = text(draw({ ...view, simulation: null, approvers: null }, null))
    expect(said).not.toContain('Checked on practice copies')
    expect(said).not.toContain('Who approves each run')
  })

  it('offers one primary action, Approve and deploy, and Decline, with the reasons the platform lists', () => {
    const html = draw(view, null)
    expect(html).toContain('Approve and deploy')
    expect(html).toContain('Decline')
    expect(html).not.toMatch(/>Approve</)
  })

  it('says Nothing went live in every gone state', () => {
    for (const status of ['expired', 'withdrawn', 'replaced'] as const) {
      expect(text(draw({ ...view, approval: { ...view.approval, status }, you_can_decide: false, deploy: null }, null)), status).toContain('Nothing went live.')
    }
  })
})

describe('a change’s approval after the yes', () => {
  it('never says the workflow is back on while it is paused', () => {
    const words = text(draw(CHANGE_LIVE, workflow('paused')))
    expect(words).not.toContain('Back on')
    expect(words).toContain('Approved by Bob. Version 2 is live.')
    expect(words).toContain('Now Paused')
  })

  it('says what a change reads and changes in the report’s words, as before it deploys the same way', () => {
    const words = text(draw(bobChange as DeployApprovalView, null))
    expect(words).toContain('What it reads and changes')
    expect(words).not.toContain('waits for an Approver on each run')
  })

  it('wears the approval’s own pill once its version is live, never a state the workflow may have left', () => {
    expect(deployApprovalPill(CHANGE_LIVE)).toEqual({ label: 'Approved', tone: 'ok' })
  })

  it('says the old version keeps running only while the yes is awaited, never beside Version 2 is live (walk 5, H1-06)', () => {
    const base = (bobChange as DeployApprovalView).change!.base_version
    expect(text(draw(bobChange as DeployApprovalView, null))).toContain(`Version ${base} keeps running until an Approver says yes.`)
    const live = text(draw(CHANGE_LIVE, workflow('on')))
    expect(live).toContain('Version 2 is live.')
    expect(live).not.toContain('keeps running until an Approver says yes')
  })
})

describe('the deploy approval page for Deploy to live again (DG15b)', () => {
  const view = bobAgain as DeployApprovalView
  const shown = text(draw(view, null))
  const LINE = 'Jira: https://acme.atlassian.net as ops@acme.test, now https://acme-new.atlassian.net as ops@acme.test'

  it('is titled for the system that changed, not for a draft', () => {
    expect(shown).toContain('Deploy to live again, after a system changed')
    expect(shown).not.toContain('from Carol’s draft')
    expect(shown).not.toContain('This needs your approval to go live.')
  })

  it('leads with what changed, then says the workflow itself did not, then the usual sections and the decision', () => {
    const at = (words: string) => shown.indexOf(words)
    expect(shown).toContain(LINE)
    expect(at('What changed')).toBeLessThan(at(LINE))
    expect(at(LINE)).toBeLessThan(at('The workflow itself didn’t change.'))
    expect(at('The workflow itself didn’t change.')).toBeLessThan(at('What it reads and changes'))
    expect(at('What looks risky')).toBeLessThan(at('Approve and deploy'))
    expect(at('Approve and deploy')).toBeLessThan(at('What the platform added and checked'))
  })

  it('offers Approve and deploy and Decline to the Approver who may decide', () => {
    const html = draw(view, null)
    expect(html).toContain('Approve and deploy')
    expect(html).toContain('Decline')
  })

  it('draws no What changed for an ordinary draft', () => {
    expect(text(draw(bobSetUp as DeployApprovalView, null))).not.toContain('What changed')
  })

  it('says it stays off when a draft was declined', () => {
    const declined: DeployApprovalView = { ...view, approval: { ...view.approval, status: 'declined', decided_by: 'Bob' }, you_can_decide: false }
    expect(text(draw(declined, null))).toContain('Bob declined it. It stays off.')
  })
})

describe('a deploy approval that ended with its deploy (ADR 0061, amended 13 Dec 2026, I19)', () => {
  const NOT_AN_OPERATOR = 'The person who pressed Deploy to live is no longer an Operator, so it never went live. An Operator can press Deploy to live again.'
  const ended: DeployApprovalView = {
    ...(bobSetUp as DeployApprovalView),
    approval: { ...(bobSetUp as DeployApprovalView).approval, status: 'ended' },
    you_can_decide: false,
    why_not: NOT_AN_OPERATOR,
    deploy: { ...(bobSetUp as DeployApprovalView).deploy!, state: 'failed', words: NOT_AN_OPERATOR },
  }

  it('reads Cancelled, with the deploy’s own line and no way to decide', () => {
    expect(deployApprovalPill(ended).label).toBe('Cancelled')
    const html = draw(ended, null)
    expect(text(html)).toContain(NOT_AN_OPERATOR)
    expect(html).not.toMatch(/>Approve and deploy</)
    expect(html).not.toContain('Decline')
  })

  it('says nothing went live once, whatever words the deploy kept', () => {
    const changed = 'It changed since Deploy to live was pressed, so nothing went live. Press Deploy to live again.'
    const words = text(draw({ ...ended, deploy: { ...ended.deploy!, words: changed } }, null))
    expect(words).toContain(changed)
    expect(words.match(/went live/gi)).toHaveLength(1)
  })
})

describe('the Checks box holds the decision', () => {
  const view = bobSetUp as DeployApprovalView
  const checks = (html: string) => /aria-label="Checks"[\s\S]*?<\/section><\/div>/.exec(html)?.[0] ?? ''

  it('puts the risk result, then the buttons, inside the box, and a decided state in its place', () => {
    const waiting = text(checks(draw(view, null)))
    expect(waiting.indexOf('Nothing looks risky.')).toBeLessThan(waiting.indexOf('Approve and deploy'))
    expect(waiting.indexOf('Approve and deploy')).toBeLessThan(waiting.indexOf('Decline'))
    const decided = text(checks(draw(SET_UP, workflow('on'))))
    expect(decided).toContain('Approved by Bob')
    expect(decided).not.toContain('Approve and deploy')
  })

  it('keeps who may not decide, and why, in the box', () => {
    const carol = text(checks(draw({ ...view, you_can_decide: false, why_not: 'You can’t approve your own draft.' }, null)))
    expect(carol).toContain('You can’t approve your own draft.')
  })

  it('shows a version not yet tried with an open circle, not a tick, in the practice line', () => {
    const never: SimulationView = { state: 'not_started', started_at: null, case_seconds: 60, tried: 0, passed: 0, cases: [], not_tried: [], said: null, can_try_again: false }
    const html = checks(draw({ ...view, simulation: never }, null))
    expect(text(html)).toContain('Not tried on practice copies yet.')
    expect(html).toContain('openCircle')
    expect(html).not.toMatch(/Not tried on practice copies yet\.[\s\S]*<path d="M5 12\.5l4\.5 4\.5/)
  })
})
