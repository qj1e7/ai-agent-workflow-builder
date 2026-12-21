import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { readFileSync } from 'node:fs'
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
import type { DecisionCard, DeployApprovalView, SimulationView, UseCaseView } from '../../api/types'
import { lineText } from '../decision/card'
import { DeployApproval } from './DeployApprovalPage'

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
const story = (name: string) => JSON.parse(readFileSync(new URL(`../../../../contracts/fixtures/decision-cards/${name}.json`, import.meta.url), 'utf8')) as DecisionCard
/** The words as they read. A card's line is drawn in pieces, with nothing between them. */
const text = (html: string) => html.replace(/<(span|bdi)>([^<]*)<\/\1>/g, '$2').replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

const deployAt = (state: NonNullable<DeployApprovalView['deploy']>['state'], over: Partial<NonNullable<DeployApprovalView['deploy']>> = {}): DeployApprovalView => ({
  ...(bobSetUp as DeployApprovalView),
  approval: { ...(bobSetUp as DeployApprovalView).approval, status: 'approved', approved_by: ['Bob'], decided_by: 'Bob' },
  you_can_decide: false,
  card: story('draft.approved'),
  deploy: { ...(bobSetUp as DeployApprovalView).deploy!, state, approved_by: 'Bob', use_case_id: WORKFLOW, ...over },
})
const SET_UP = deployAt('on')
const CHANGE_LIVE: DeployApprovalView = {
  ...(bobChange as DeployApprovalView),
  approval: { ...(bobChange as DeployApprovalView).approval, status: 'approved', approved_by: ['Bob'], decided_by: 'Bob' },
  you_can_decide: false,
  card: story('change.approved'),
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
  const ends = bobSetUp as DeployApprovalView
  const LINE = 'Until Thursday 19 Nov at 09:03. If nobody answers by then, nothing goes live.'

  it('says it to the Approver who decides and to the person who sent it, once', () => {
    expect(text(draw(ends, null)).split(LINE)).toHaveLength(2)
    const sender = text(draw({ ...ends, you_can_decide: false, why_not: 'Waiting for an Approver.' }, null))
    expect(sender).toContain(`${LINE} `)
    expect(sender).toContain('Waiting for an Approver.')
  })

  it('asks people to check Teams before sharing a deploy approval with a lost delivery reply', () => {
    const view = bobSetUp as DeployApprovalView
    const words = text(draw({ ...view, approval: { ...view.approval, posted: 'unconfirmed' } }, null))
    expect(words).toContain('Check the Teams channel before sharing the approval link.')
    expect(words).toContain('Delivery is unconfirmed.')
  })

  it('keeps who was reminded and when, under the end', () => {
    const reminded = [{ at: '2026-11-18T01:30:00Z', said: 'Reminded Bob. Asked Dan, the backup.' }]
    for (const you_can_decide of [true, false]) {
      const words = text(draw({ ...ends, you_can_decide, approval: { ...ends.approval, reminded } }, null))
      expect(words.indexOf('Today, 9:30: Reminded Bob. Asked Dan, the backup.')).toBeGreaterThan(words.indexOf(LINE))
    }
  })

  it('says nothing about nobody answering once it is decided, as the card keeps only the day it had', () => {
    expect(text(draw(ends, null))).toContain('If nobody answers')
    expect(text(draw(deployAt('on'), null))).not.toContain('If nobody answers')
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

  it('says where it stands in the card’s words, then where the workflow stands now, from the workflow itself', () => {
    const words = text(draw(SET_UP, workflow('on')))
    expect(words).toContain(lineText(story('draft.approved').stands))
    expect(words).toContain('Now Live')
  })

  it('says where it is paused when it was paused since', () => {
    expect(text(draw(SET_UP, workflow('paused')))).toContain('Now Paused')
  })

  it('shows no way to a workflow while the platform still moves it', () => {
    expect(text(draw(deployAt('moved', { use_case_id: null }), null))).not.toContain('Open it')
  })
})

describe('the deploy approval page an Approver reads', () => {
  const view = bobSetUp as DeployApprovalView
  const shown = text(draw(view, null))

  it('leads with the decision card, its title the page’s, then the buttons, then Details', () => {
    const html = draw(view, null)
    expect(/<h1[^>]*>(.*?)<\/h1>/.exec(html)?.[1]).toContain('Release check')
    expect(html.match(/<h1/g)).toHaveLength(1)
    expect(html.indexOf('>Workflows<')).toBeLessThan(html.indexOf('<h1'))
    for (const row of view.card.rows) for (const line of row.lines) expect(shown).toContain(lineText(line))
    expect(shown.indexOf('If nobody answers by then, nothing goes live.')).toBeLessThan(shown.indexOf('Approve and deploy'))
    expect(shown.indexOf('Approve and deploy')).toBeLessThan(shown.indexOf('Details'))
    for (const folded of ['What it reads and changes', 'Settings', 'What the platform added and checked']) expect(shown.indexOf(folded)).toBeGreaterThan(shown.indexOf('Details'))
  })

  it('says above the buttons that part of the card is cut short, with a link to all of it, and says nothing when all is shown', () => {
    const whole = 'Changed “Read”: the address changed from https://a.example to https://b.example. '.repeat(5)
    const rows = view.card.rows.map((row) => (row.about === 'changed' ? { ...row, lines: [[{ text: `${whole.slice(0, 299)}…`, ours: false, full: whole }]] } : row))
    const html = draw({ ...view, card: { ...view.card, rows } }, null)
    const said = text(html)
    expect(said).toContain('Part of this is cut short. Read it whole below Approve and deploy')
    expect(html).toContain('href="#in-full"')
    expect(html).toMatch(/<h2 id="in-full"[^>]*>In full/)
    expect(shown).not.toContain('cut short')
    expect(text(draw({ ...view, card: { ...view.card, rows }, you_can_decide: false, why_not: 'You asked for it.' }, null))).not.toContain('cut short')
  })

  it('says nothing the card says a second time, and never the AI’s words as its own', () => {
    expect(shown.split('Waiting for approval')).toHaveLength(2)
    expect(shown).not.toMatch(/needs your approval|What looks risky|from Carol’s draft|Ends /)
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
    expect(carol).toContain('Every Monday at 9:00')
  })

  it('says each key renewed, where the deploy is read (ADR 0061)', () => {
    const at = '2026-11-17T01:24:00Z'
    const renewed: DeployApprovalView = { ...view, systems: [{ system: 'Jira', address: 'https://jira.example.test', account: 'bot@example.test', practice: false, renewed_by: 'Alice', renewed_at: at }] }
    expect(text(draw(renewed, null))).toMatch(/Jira Key renewed by Alice, .*9:24\./)
    expect(shown).not.toContain('renewed by')
  })

  it('never shows the platform’s own address of a practice system or a Tell’s place', () => {
    const inside: DeployApprovalView = {
      ...view,
      systems: [
        { system: 'Jira', address: 'http://platform-api:8000/practice-jira', account: 'ops3@example.test', practice: true },
        { system: 'Teams', address: 'flow:aaaaaaaaaaaaaaaa', account: null, practice: false, said: 'Teams, through flow …a1b2' },
      ],
    }
    expect(text(draw(inside, null))).not.toMatch(/platform-api|flow:aaaa/)
  })

  it('shows the whole of a text the card cut, though nothing else on the page holds it', () => {
    const why = `“Make the ticket” ${'asks for a lot, '.repeat(30)}and no more.`
    const cut: DecisionCard = { ...view.card, rows: [{ about: 'risk', label: 'Risk', lines: [[{ text: `${why.slice(0, 299)}…`, ours: false, full: why }]] }] }
    const said = text(draw({ ...view, card: cut }, null))
    expect(said).toContain(`In full Risk ${why}`)
  })

  it('says the names of blocks as quoted bold text, with no grey chip', () => {
    const html = draw(view, null)
    expect(html).toContain('“')
    expect(html).not.toMatch(/class="[^"]*quoted_/)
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
    expect(said).toContain('Who approves above 20 records Any Approver but Carol, in the Portal.')
    expect(said).not.toContain('Who approves each run')
    expect(said).not.toContain('A run that proposes a change waits for that yes')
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
})

describe('the risk of a version that deletes something', () => {
  it('stands out only when it is high', () => {
    const view = bobSetUp as DeployApprovalView
    const needs = (level: 'high' | 'normal'): NonNullable<DeployApprovalView['needs']> => ({ approvers: 2, choice: 'always_ask', level, reasons: [], too_few: false })
    expect(draw({ ...view, needs: needs('high') }, null)).toContain('data-high-risk')
    expect(draw({ ...view, needs: needs('normal') }, null)).not.toContain('data-high-risk')
  })
})

describe('a request that is over', () => {
  it.each(['draft.declined', 'draft.expired', 'draft.ended'])('%s: the card says where it stands, with no way to decide', (name) => {
    const card = story(name)
    const status = name === 'draft.declined' ? 'declined' : 'expired'
    const html = draw({ ...(bobSetUp as DeployApprovalView), card, approval: { ...(bobSetUp as DeployApprovalView).approval, status }, you_can_decide: false, why_not: 'It’s not waiting for approval any more.' }, null)
    expect(text(html)).toContain(lineText(card.stands))
    expect(text(html)).not.toContain('It’s not waiting for approval any more.')
    expect(html).not.toMatch(/>(Approve and deploy|Decline)</)
  })

  it('offers nothing on a request the gate refuses, even when an old read still says Bob may decide', () => {
    const view = bobSetUp as DeployApprovalView
    expect(draw({ ...view, card: { ...view.card, state: 'invalid', tag: 'Can’t be approved' } }, null)).not.toMatch(/>(Approve and deploy|Decline)</)
  })
})

describe('a change’s approval after the yes', () => {
  it('never says the workflow is back on while it is paused', () => {
    const words = text(draw(CHANGE_LIVE, workflow('paused')))
    expect(words).not.toContain('Back on')
    expect(words).toContain(lineText(story('change.approved').stands))
    expect(words).toContain('Now Paused')
  })

  it('says what a change reads and changes in the report’s words, as before it deploys the same way', () => {
    const words = text(draw(bobChange as DeployApprovalView, null))
    expect(words).toContain('What it reads and changes')
    expect(words).not.toContain('waits for an Approver on each run')
  })

  it('says the old version keeps running only while the yes is awaited, never beside Version 2 is live (walk 5, H1-06)', () => {
    const base = (bobChange as DeployApprovalView).change!.base_version
    expect(text(draw(bobChange as DeployApprovalView, null))).toContain(`Version ${base} keeps running until an Approver says yes.`)
    const live = text(draw(CHANGE_LIVE, workflow('on')))
    expect(live).not.toContain('keeps running until an Approver says yes')
  })
})

describe('the deploy approval page for Deploy to live again (DG15b)', () => {
  it('says the system that moved, and offers the decision to the Approver who may decide', () => {
    const view = bobAgain as DeployApprovalView
    const shown = text(draw(view, null))
    expect(shown).toContain('Jira: was https://acme.atlassian.net as ops@acme.test, now https://acme-new.atlassian.net as ops@acme.test.')
    expect(shown).toContain('The workflow itself didn’t change.')
    expect(shown).toContain('Approve and deploy Decline')
  })
})

describe('a version not yet tried on practice copies', () => {
  it('shows an open circle, not a tick', () => {
    const never: SimulationView = { state: 'not_started', started_at: null, case_seconds: 60, tried: 0, passed: 0, cases: [], not_tried: [], said: null, can_try_again: false }
    const html = draw({ ...(bobSetUp as DeployApprovalView), simulation: never }, null)
    expect(text(html)).toContain('Not tried on practice copies yet.')
    expect(html).toContain('openCircle')
  })
})

describe('what differs from the version in use (ADR 0074, build step 2)', () => {
  const CHANGE = bobChange as DeployApprovalView
  const AGAIN = bobAgain as DeployApprovalView
  const part = (view: DeployApprovalView): string => /<div class="[^"]*" data-compared[^>]*>.*?<\/details>/.exec(draw(view, null))?.[0] ?? ''

  it('lists each difference in a fold of its own, and says when no version was approved before', () => {
    expect(text(part(CHANGE))).toBe(`What differs from version 1 Version 1 was in use when this was sent. ${CHANGE.compared!.changes.join(' ')} No version of this workflow was approved before, so read all of it.`)
    expect(part(CHANGE)).not.toContain('<a ')
  })

  it('links to the last approved version’s own approval page', () => {
    expect(text(part(AGAIN))).toContain('The last version an Approver approved is version 1. Bob approved it on 12 Oct 2026. Open that approval')
    expect(part(AGAIN)).toContain('href="/deploy-approvals/apr_01JFIRSTYES"')
  })

  it('draws a request from before the platform kept it, and a new workflow, without the part', () => {
    expect(part({ ...CHANGE, compared: null })).toBe('')
    expect(part(bobSetUp as DeployApprovalView)).toBe('')
  })
})
