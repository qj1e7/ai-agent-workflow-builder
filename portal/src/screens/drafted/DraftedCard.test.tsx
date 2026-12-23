import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import drafting from '../../../../contracts/fixtures/builder/drafted.drafting.json'
import leftOut from '../../../../contracts/fixtures/builder/drafted.left-out.json'
import notChanged from '../../../../contracts/fixtures/builder/drafted.not-changed.json'
import notDrafted from '../../../../contracts/fixtures/builder/drafted.not-drafted.json'
import question from '../../../../contracts/fixtures/builder/drafted.question.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import approvalOff from '../../../../contracts/fixtures/builder/drafted.approval-off.json'
import declined from '../../../../contracts/fixtures/builder/drafted.declined.json'
import deployed from '../../../../contracts/fixtures/builder/drafted.deployed.json'
import deployedOff from '../../../../contracts/fixtures/builder/drafted.deployed-off.json'
import deploying from '../../../../contracts/fixtures/builder/drafted.deploying.json'
import testFailed from '../../../../contracts/fixtures/builder/drafted.test-failed.json'
import waitingOff from '../../../../contracts/fixtures/builder/drafted.waiting-approval-off.json'
import simulated from '../../../../contracts/fixtures/builder/drafted.simulated.json'
import simulating from '../../../../contracts/fixtures/builder/drafted.simulating.json'
import waiting from '../../../../contracts/fixtures/builder/drafted.waiting.json'
import open from '../../../../contracts/fixtures/builder/drafted.sandbox-open.json'
import draftUseCase from '../../../../contracts/fixtures/builder/use-case.draft.json'
import bobSetUp from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import carolSetUp from '../../../../contracts/fixtures/builder/deploy-approval.carol.json'
import cant from '../../../../contracts/fixtures/planner/answer.cant.json'
import part from '../../../../contracts/fixtures/planner/answer.part.json'
import setupCard from '../../../../contracts/fixtures/planner/answer.setup_card.json'
import { ApiProvider } from '../../api/context'
import { draftedKey, stillMoving } from '../../api/draftedQueries'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { CantReply, DraftedWorkflowView, ExplainSetting, Me, PartReply, PlannerReply, RefinementView, SetupCardReply, DeployApprovalView, UseCaseView } from '../../api/types'
import { Answer, type Page } from '../home/AnswerCards'
import { ChatProvider } from '../home/ChatProvider'
import { AskPlanner, CardLive } from '../home/primary'
import { DraftedCard } from './DraftedCard'
import { REFINE_IT, REFINE_NEVER, roundWords } from './Refinement'
import { DeployApproval } from './DeployApprovalPage'

const PAGE: Page = { ask: () => undefined, edit: () => undefined, box: () => undefined }
const WORDS = 'Draft an n8n workflow that every Monday at 9:00 checks langchain-ai/langgraph for a new release and raises a ticket in MOCK'
const scope = createDevSession(null).cacheScope()
const BOB: Me = { id: 'u_bob', display: 'Bob', roles: ['approver'] }

function render(node: React.ReactNode, { me, view, useCase, readFailed }: { me?: Me; view?: DraftedWorkflowView; useCase?: UseCaseView; readFailed?: boolean } = {}): string {
  const queryClient = new QueryClient()
  if (me) queryClient.setQueryData(['me', scope], me)
  if (view) {
    const queryKey = draftedKey(scope, view.drafted_id)
    queryClient.setQueryData(queryKey, view)
    if (readFailed) queryClient.getQueryCache().build(queryClient, { queryKey }).setState({ status: 'error', error: new Error('offline'), fetchStatus: 'idle' })
  }
  if (useCase) queryClient.setQueryData(keys.useCase(scope, useCase.use_case_id), useCase)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ChatProvider>{node}</ChatProvider>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replaceAll('&quot;', '"').replace(/\s+/g, ' ').trim()
/** The card's foot and links. The Approval step buttons sit in its body and have their own tests. */
const buttons = (html: string) =>
  [...html.matchAll(/<(?:button|a)\b[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? '')).filter((label) => !/^(?:Remove the step|Put it back)/.test(label))
const card = (view: DraftedWorkflowView, revision = view.card_revision) => render(<DraftedCard draftedId={view.drafted_id} revision={revision} />, { view })
const DEPLOYED = deployed as DraftedWorkflowView
/** The workflow the deploy went live as. */
const LIVE: UseCaseView = { ...(draftUseCase as UseCaseView), use_case_id: 'uc_01JDRAFTRELEASE', name: 'Release check', state: 'on' }
const WAITING_WORDS = 'Waiting for an Approver. You can’t approve your own draft.'
const OFF_WORDS = 'Approval is off, so it goes live as soon as you deploy it.'

describe('the drafted workflow card', () => {
  it('offers to read the same draft again if polling fails with a stale working status', () => {
    const view = drafting as DraftedWorkflowView
    const html = render(<DraftedCard draftedId={view.drafted_id} revision={view.revision} />, { view, readFailed: true })
    expect(html).toContain('role="alert"')
    expect(text(html)).toContain('I couldn’t check the draft')
    expect(text(html)).not.toContain('Working')
    expect(buttons(html)).toEqual(['Check again'])
  })

  it('shows Drafting with time going while the drafter works, and no steps the platform did not report', () => {
    const html = card(drafting as DraftedWorkflowView)
    expect(text(html)).toContain('Drafting your workflow')
    expect(text(html)).toContain('Revision 1 Draft')
    expect(html).not.toContain('aria-label="Steps"')
    expect(buttons(html)).toEqual([])
  })

  it('reads like any draft: its steps, In short, what was added, and one main button, Send for approval, leaving Start from the Portal out', () => {
    const html = card(ready as DraftedWorkflowView)
    const words = text(html)
    expect(words).toContain('Release check')
    expect(words).toContain('Revision 2 Draft')
    expect(words).toContain('Every Monday')
    expect(words).not.toContain('Start from the Portal')
    expect(html).toContain('data-in-short')
    expect(words).toMatch(/Added \d+ things? every workflow needs\./)
    expect(buttons(html)).toEqual(['Ask for a change', 'Edit in the sandbox', 'Send for approval', 'Discard'])
    for (const retired of ['Turn on', 'Try again', 'An Approver checks it once']) expect(words, retired).not.toContain(retired)
  })

  /** Walk of 18 Dec: four small notes sat under the sentence. How it was built is detail, so it waits under one fold. */
  it('folds how it was built under one summary, closed, and keeps what was set for the person in view', () => {
    const html = card(ready as DraftedWorkflowView)
    const fold = /<details[^>]*><summary>How it was built<\/summary>(.*?)<\/details>/s.exec(html)
    expect(fold, 'one fold for how it was built').not.toBeNull()
    expect(text(fold![1]!)).toMatch(/Added \d+ things? every workflow needs\./)
    expect(html).not.toMatch(/<details[^>]* open/)
  })

  it('says what the platform set on a block for the person, before Deploy to live', () => {
    const base = ready as DraftedWorkflowView
    const said = ['The platform set the Site in ', 'Read the page', ' to ', 'https://codesparks.atlassian.net', '.']
    const line = said.map((part, index) => ({ text: part, quoted: index % 2 === 1 }))
    const report = base.report && { ...base.report, set_for_you: [line] }
    expect(text(card({ ...base, report }))).toContain('The platform set the Site in “Read the page” to “https://codesparks.atlassian.net”')
    expect(card(base)).not.toContain('data-set-for-you')
  })

  it('names a step whose key the platform cannot check, and says nothing for a workflow with none', () => {
    const base = ready as DraftedWorkflowView
    const line = [
      { text: 'Find the charge', quoted: true },
      { text: ' needs a key the platform can’t check.', quoted: false },
    ]
    const told = { ...base, report: base.report && { ...base.report, keys_not_checked: line } }
    expect(text(card(told))).toContain('“Find the charge” needs a key the platform can’t check.')
    expect(buttons(card(told))).toEqual(buttons(card(base)))
    expect(card(base)).not.toContain('data-keys-not-checked')
  })

  it('wraps its step line onto more rows in a narrow card, so nothing scrolls sideways (team lead, 11 Dec 2026)', () => {
    expect(card(ready as DraftedWorkflowView)).toMatch(/class="[^"]*_wraps_[^"]*"/)
  })

  it('puts the reason where Deploy to live would be when it cannot be pressed, never a dead button', () => {
    const html = card(question as DraftedWorkflowView)
    expect(text(html)).toContain('Answer this question, then 1 more')
    expect(buttons(html)).not.toContain('Send for approval')
    expect(buttons(html).slice(-2)).toEqual(['Edit in the sandbox', 'Discard'])
    expect(html).not.toContain('disabled')
  })

  it('says the approval is off beside Deploy to live while the switch is off', () => {
    const html = card(approvalOff as DraftedWorkflowView)
    expect(text(html)).toContain(OFF_WORDS)
    expect(buttons(html), 'with approval off the one button deploys').toContain('Deploy to live')
    expect(buttons(html)).not.toContain('Send for approval')
    expect(text(card(ready as DraftedWorkflowView))).not.toContain(OFF_WORDS)
  })

  describe('what looks risky', () => {
    const note = (block: string, what: string) => ({ rule: 'operation_off', block, what, why: 'n8n’s own blocks don’t ask for approval on each run.', clears: 'note', takes: '' }) as const
    const base = ready as DraftedWorkflowView
    const withNotes = (flags: ReturnType<typeof note>[], risky = flags.length) => ({ ...base, risky, report: base.report === null ? null : { ...base.report, flags } }) as DraftedWorkflowView

    it('F34: says only that there are no extra risk notes, beside what it can still change and what practice showed', () => {
      const html = card(withNotes([]))
      expect(text(html)).toContain('No extra risk notes. It can create Jira tickets in MOCK, each after approval. Practice copies aren’t set up here, so nothing was tried.')
      expect(text(html)).not.toContain('Nothing looks risky')
      expect(html).not.toMatch(/<summary>[^<]*risky/)
    })

    it('says nothing about risk before the report exists', () => {
      expect(text(card({ ...base, risky: 0, report: null }))).not.toContain('looks risky')
    })

    it.each([
      [1, '1 thing looks risky. See it'],
      [3, '3 things look risky. See them'],
    ])('counts %i risk notes from the one count, with the notes under a disclosure that opens closed', (count, summary) => {
      const flags = Array.from({ length: count }, (_, at) => note(`Block ${String(at)}`, `Does something ${String(at)}`))
      const html = card(withNotes(flags))
      const fold = [...html.matchAll(/<details\b[\s\S]*?<\/details>/g)].map(([one]) => one).find((one) => one.includes('risk')) ?? ''
      expect(fold, 'closed until opened').not.toMatch(/<details[^>]*\bopen/)
      expect(text(fold).startsWith(summary)).toBe(true)
      for (const [at, flag] of flags.entries()) {
        expect(text(fold)).toContain(flag.what)
        expect(text(fold), 'where, as the block’s own name').toMatch(new RegExp(`In “Block ${String(at)}” ?\\.`))
      }
      expect(text(fold), 'a note has no one to clear it, so it says no such thing').not.toMatch(/may accept|can add|Operator|Approver/)
    })

    it('counts from the platform’s count, not from the notes it lists', () => {
      expect(text(card(withNotes([note('Block', 'Does something')], 3)))).toContain('3 things look risky.')
    })

    it('never lists a stop in the fold, and never says flag', () => {
      const stop = { rule: 'block_off', block: 'Execute Command', what: 'Can’t run here', why: 'n8n never loads it.', clears: 'cant_run', takes: 'Nobody can clear it in the app.' } as const
      const html = card({ ...withNotes([note('Block', 'Does something')]), report: { ...(base.report as NonNullable<typeof base.report>), flags: [note('Block', 'Does something'), stop] } })
      expect(text(html)).not.toContain('Can’t run here')
      expect(text(html)).not.toMatch(/\bflags?\b/i)
    })
  })

  describe('the Approval step rows', () => {
    const base = ready as DraftedWorkflowView
    const kept = [{ write: 'Make the ticket', kept: true, words: 'It waits for an Approver on each run, before each ticket is made.', from_words: false }]
    const removed = [{ write: 'Make the ticket', kept: false, words: 'Nothing waits for an Approver on each run before each ticket is made.', from_words: false }]
    const stepButtons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? '')).filter((label) => /^(?:Remove the step|Put it back)/.test(label))

    it('draws one row for each write with Remove the step where the step stands', () => {
      const html = card({ ...base, approval_steps: kept })
      expect(text(html)).toContain('Approval step Ask an Approver It waits for an Approver on each run, before each ticket is made.')
      expect(stepButtons(html)).toEqual(['Remove the step before “Make the ticket”'])
    })

    it('says From your words on a step the person’s own words asked for, and on no other', () => {
      const said = card({ ...base, approval_steps: kept.map((step) => ({ ...step, from_words: true })) })
      expect(text(said)).toContain('before each ticket is made. From your words')
      expect(text(card({ ...base, approval_steps: kept }))).not.toContain('From your words')
    })

    it('draws a removed step with Put it back, the words it was removed in and the risk note, marked in words as well as colour', () => {
      const html = card({ ...base, approval_steps: removed })
      expect(text(html)).toContain('Nothing waits for an Approver on each run before each ticket is made.')
      expect(text(html)).toContain('Risk note: Creates each ticket with no approval on each run')
      expect(text(html)).toContain('Without “Ask an Approver”, nobody sees a ticket before it is made.')
      expect(stepButtons(html)).toEqual(['Put it back before “Make the ticket”'])
    })

    it('draws no row for a draft that writes nothing', () => {
      expect(text(card({ ...base, approval_steps: [] }))).not.toContain('Approval step')
    })

    it('draws the row with no button where the card offers no change: while waiting, in the sandbox, and outside the chat', () => {
      for (const view of [waiting, open] as DraftedWorkflowView[]) {
        const html = card({ ...view, approval_steps: kept })
        expect(text(html)).toContain('Approval step')
        expect(stepButtons(html), view.state).toEqual([])
      }
      const cache = new QueryClient()
      cache.setQueryData(draftedKey(scope, base.drafted_id), { ...base, approval_steps: kept })
      const outside = renderToStaticMarkup(
        <QueryClientProvider client={cache}>
          <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
            <MemoryRouter>
              <DraftedCard draftedId={base.drafted_id} revision={base.card_revision} />
            </MemoryRouter>
          </ApiProvider>
        </QueryClientProvider>,
      )
      expect(text(outside), 'the row is there').toContain('Approval step')
      expect(outside, 'but no button, since nothing could send the change').not.toContain('Remove the step')
    })
  })

  it('once Deploy to live is pressed with approval on, it waits for an Approver, with no button its author could press but Discard', () => {
    const html = card(waiting as DraftedWorkflowView)
    expect(text(html)).toContain('Revision 2 Waiting for approval')
    expect(text(html)).toContain(WAITING_WORDS)
    expect(text(html).split('You can’t approve your own draft').length - 1, 'the platform’s own reason is not said a second time').toBe(1)
    expect(buttons(html)).toEqual(['Discard'])
  })

  it('keeps Deploy to live on a waiting deploy once approval is off, since a second press goes at once', () => {
    const html = card(waitingOff as DraftedWorkflowView)
    expect(text(html)).toContain(WAITING_WORDS)
    expect(text(html)).toContain(OFF_WORDS)
    expect(buttons(html)).toContain('Deploy to live')
  })

  it('says a deploy on its way is being deployed, with nothing to press but Discard', () => {
    const html = card(deploying as DraftedWorkflowView)
    expect(text(html)).toContain('Revision 2 Draft')
    expect(text(html)).toContain('being deployed to live now.')
    expect(buttons(html)).not.toContain('Send for approval')
    expect(html).not.toContain('disabled')
  })

  it('after the yes and a passing test run, it says who approved it, reads On, and offers Open it', () => {
    const html = render(<DraftedCard draftedId={DEPLOYED.drafted_id} revision={DEPLOYED.card_revision} />, { view: DEPLOYED, useCase: LIVE })
    const words = text(html)
    expect(words).toContain('Revision 2 Live')
    expect(words).toContain('Approved by Bob, and deployed to live. The check passed, so it’s live.')
    expect(buttons(html)).toEqual(['Open it'])
    expect(html).toContain('href="/workflows/uc_01JDRAFTRELEASE"')
  })

  it('reads Paused once the workflow it went live as is paused since', () => {
    const html = render(<DraftedCard draftedId={DEPLOYED.drafted_id} revision={DEPLOYED.card_revision} />, { view: DEPLOYED, useCase: { ...LIVE, state: 'paused' } })
    expect(text(html)).toContain('Revision 2 Paused')
  })

  it('says it went live with approval off, and names no Approver', () => {
    const view = deployedOff as DraftedWorkflowView
    const words = text(render(<DraftedCard draftedId={view.drafted_id} revision={view.card_revision} />, { view, useCase: LIVE }))
    expect(words).toContain('Deployed to live with approval off. The check passed, so it’s live.')
    expect(words).not.toContain('Approved by')
  })

  it('after a test run that did not pass, it says why and that nothing went live, and offers Deploy to live again', () => {
    const html = card(testFailed as DraftedWorkflowView)
    expect(text(html)).toContain('The check stopped, so it never went live.')
    expect(text(html)).not.toContain('The workflow stays as it was.')
    expect(buttons(html), 'no Discard once a deploy moved it: Delete on its page removes it (W16h A1)').toEqual(['Ask for a change', 'Send for approval'])
    expect(buttons(card({ ...(testFailed as DraftedWorkflowView), can_edit_in_n8n: true }))).toEqual(['Ask for a change', 'Edit in the sandbox', 'Send for approval'])
  })

  it('after n8n did not take it, it says so and the same button tries it again', () => {
    const base = deploying as DraftedWorkflowView
    const stuck = { ...base, state: 'draft', can_deploy: true, why_not_deploy: null, deploy: { ...base.deploy!, stuck: true, words: 'n8n didn’t take it. Press Deploy to live to try again.' } } as DraftedWorkflowView
    const html = card(stuck)
    expect(text(html)).toContain('n8n didn’t take it. Press Deploy to live to try again.')
    expect(buttons(html)).toContain('Send for approval')
    expect(buttons(html)).not.toContain('Try again')
  })

  it('stays a Draft once declined, says by whom and why, and keeps every way forward (W16h A2)', () => {
    const base = declined as DraftedWorkflowView
    const html = card({ ...base, approval: { ...base.approval!, status: 'declined', decided_by: 'Bob', reason: 'Wrong project or channel' } })
    expect(text(html)).toContain('Revision 2 Draft')
    expect(text(html)).toContain('Bob declined it: Wrong project or channel. Nothing went live.')
    expect(text(html), 'a never-live draft has nothing to stay as (W16h B5)').not.toContain('stays as it was')
    expect(buttons(html)).toEqual(buttons(card(ready as DraftedWorkflowView)))
    expect(buttons(html)).toContain('Send for approval')
  })

  it('says a new revision cancelled the waiting approval', () => {
    expect(text(card({ ...(ready as DraftedWorkflowView), replaced_waiting: true }))).toContain('This revision cancelled the waiting approval.')
  })

  it('settles an older revision into one line', () => {
    const html = card({ ...(ready as DraftedWorkflowView), card_revision: 2 }, 1)
    expect(text(html)).toContain('Revision 1. Revision 2 is below.')
    expect(buttons(html)).toEqual([])
  })

  it('says why it was not drafted, with Ask the team', () => {
    const html = card(notDrafted as DraftedWorkflowView)
    expect(text(html)).toContain('I couldn’t draft that')
    expect(buttons(html)).toEqual(['Ask the team'])
  })

  const NOT_DRAFTED = notDrafted as DraftedWorkflowView
  const BECAUSE = 'The only Jira change I can make is creating a ticket. I can’t close, delete or edit old tickets.'

  it('asks only for the missing booking system and offers Edit request without promising a reply on an unselected card', () => {
    const view: DraftedWorkflowView = { ...NOT_DRAFTED, missing: 'booking_system', words: 'Reserve a room for five on Fridays', said: BECAUSE }
    const html = render(<DraftedCard draftedId={view.drafted_id} revision={view.card_revision} restoreRequest={() => undefined} />, { view })
    expect(text(html)).toContain('Which booking system should the workflow use?')
    expect(text(html)).toContain(view.words)
    expect(text(html)).not.toMatch(/couldn’t draft|Jira|Reply with/)
    expect(buttons(html)).toEqual(['Edit request'])
    const readOnly = render(<DraftedCard draftedId={view.drafted_id} revision={view.card_revision} restoreRequest={() => undefined} />, { view, me: BOB })
    expect(text(readOnly)).toContain('Nothing was booked.')
    expect(text(readOnly)).not.toMatch(/Reply with|Edit your request/)
    expect(buttons(readOnly)).toEqual([])
  })

  it('shows a reported stage only on the corresponding drafting revision', () => {
    const progress = { revision: 1, sequence: 2, stage: 'searching_catalogue' } as const
    const view = { ...(drafting as DraftedWorkflowView), progress }
    expect(text(card(view))).toContain('Looking for available steps')
    expect(text(card({ ...view, progress: { ...progress, revision: 2 } }))).not.toContain('Looking for available steps')
    expect(text(card({ ...NOT_DRAFTED, progress }))).not.toContain('Looking for available steps')
  })

  it.each([null, '', '  ', 'I couldn’t draft that.', "I couldn't draft that"])('gives a concrete next step for a failed draft without a reason (%s)', (said) => {
    const html = card({ ...NOT_DRAFTED, said })
    expect(text(html)).toContain('Include what starts the workflow, which app to use and the result you need.')
    expect(buttons(html)).toEqual(['Ask the team'])
    expect(html).toContain('role="status"')
  })

  it('offers to edit the request only for a failed first draft in the active Operator chat', () => {
    const draw = (view: DraftedWorkflowView, me?: Me) => render(
      <AskPlanner.Provider value={() => undefined}>
        <DraftedCard draftedId={view.drafted_id} revision={view.card_revision} restoreRequest={() => undefined} />
      </AskPlanner.Provider>,
      { view, ...(me ? { me } : {}) },
    )
    expect(buttons(draw(NOT_DRAFTED))).toEqual(['Edit request', 'Ask the team'])
    expect(buttons(draw(NOT_DRAFTED, BOB))).toEqual(['Ask the team'])
    expect(buttons(draw({ ...NOT_DRAFTED, revision: 2, card_revision: 2 }))).toEqual(['Ask the team'])
    const reason = draw({ ...NOT_DRAFTED, said: BECAUSE })
    expect(text(reason)).toContain(BECAUSE)
    expect(text(reason)).not.toContain('Include what starts')
    expect(buttons(reason)).toEqual(['Edit request', 'Ask the team'])
    const alternative = draw({ ...NOT_DRAFTED, said: BECAUSE, instead: 'List the tickets not updated for 90 days' })
    expect(buttons(alternative)).toEqual(['Try “List the tickets not updated for 90 days”', 'Ask the team'])
  })

  it('names a part the Planner left out of the request on the card outside the chat (C09)', () => {
    expect(text(card(leftOut as DraftedWorkflowView))).toContain('The Planner wasn’t sure about “send a fax”. Check that the steps cover it.')
  })

  it('after a change it couldn’t make, says so first and keeps the draft as it was, with Deploy to live', () => {
    const html = card(notChanged as DraftedWorkflowView)
    const words = text(html)
    expect(words.indexOf('I couldn’t make that change. The draft is as it was.')).toBeGreaterThan(-1)
    expect(words.indexOf('I couldn’t make that change. The draft is as it was.')).toBeLessThan(words.indexOf('In short') === -1 ? Infinity : words.indexOf('In short'))
    expect(words).toContain('Release check')
    expect(buttons(html)).toEqual(buttons(card(ready as DraftedWorkflowView)))
  })

  it('says once that it couldn’t draft it, under a heading that says so, never “The n8n workflow” (walkthrough 2, B4-02)', () => {
    const words = text(card({ ...NOT_DRAFTED, said: `I couldn’t draft that. ${BECAUSE}` }))
    expect(words.startsWith('I couldn’t draft that')).toBe(true)
    expect(words).toContain(BECAUSE)
    expect(words.match(/couldn['’]t draft/gi)).toHaveLength(1)
    expect(words).not.toContain('The n8n workflow')
  })

  it('offers the task the drafter could draft instead as a button that sends it, to an Operator in the chat', () => {
    const view = { ...NOT_DRAFTED, said: `I couldn’t draft that. ${BECAUSE}`, instead: 'List the tickets not updated for 90 days' }
    const inChat = (me?: Me) => render(<AskPlanner.Provider value={() => undefined}><DraftedCard draftedId={view.drafted_id} revision={view.card_revision} /></AskPlanner.Provider>, { view, ...(me ? { me } : {}) })
    expect(buttons(inChat())).toEqual(['Try “List the tickets not updated for 90 days”', 'Ask the team'])
    expect(buttons(inChat(BOB)), 'an Approver’s words never start a draft').toEqual(['Ask the team'])
    expect(buttons(card(view)), 'outside the chat nothing could send it').toEqual(['Ask the team'])
  })
})

describe('a flag for a key the platform does not hold', () => {
  const base = ready as DraftedWorkflowView
  const view = {
    ...base,
    report: base.report && {
      ...base.report,
      flags: [{ rule: 'no_platform_key', block: 'Make the ticket', what: 'Zendesk isn’t added', why: 'The platform holds no key for it.', clears: 'needs_a_setting', takes: 'An Admin adds it in Settings.' } as const],
    },
  } as DraftedWorkflowView
  const ALICE: Me = { id: 'u_alice', display: 'Alice', roles: ['operator', 'approver', 'admin'] }
  const CAROL: Me = { id: 'u_carol', display: 'Carol', roles: ['operator'] }

  it('offers an Admin the way to add the system, and opens the picker there', () => {
    const html = render(<DraftedCard draftedId={view.drafted_id} revision={view.card_revision} />, { view, me: ALICE })
    expect(html).toMatch(/<a [^>]*href="\/settings\?tab=systems&amp;add=1"[^>]*>Add it in Settings, Systems<\/a>/)
  })

  it('offers no way to add a system the platform can’t add, so the card never points to a dead end (walk Z1, W5)', () => {
    const flag = { rule: 'no_platform_key', block: 'Email open bugs', what: 'Uses a system the platform has no key for', why: 'The block runs only with a key the platform made.', clears: 'cant_run', takes: 'Nobody can clear it in the app. The platform itself would have to change.' } as const
    const outlook = { ...view, report: view.report && { ...view.report, flags: [flag] } } as DraftedWorkflowView
    const html = render(<DraftedCard draftedId={outlook.drafted_id} revision={outlook.card_revision} />, { view: outlook, me: ALICE })
    expect(html).toContain('Nobody can clear it in the app.')
    expect(html).not.toContain('Add it in Settings, Systems')
  })

  it('offers it to nobody who cannot add a system, an Operator who is no Admin included (ADR 0069)', () => {
    for (const me of [BOB, CAROL]) expect(render(<DraftedCard draftedId={view.drafted_id} revision={view.card_revision} />, { view, me })).not.toContain('Add it in Settings, Systems')
  })
})

/** The simulated fixture's result in the one practice wording: 6 cases, 1 failed and 1 not tried. */
const SIMULATED_LEAD = 'Checked on practice copies: 1 of 6 cases failed, 1 not tried.'

describe('the drafted card’s simulation (ADR 0054, PR 7)', () => {
  const STILL_TESTS = 'It’s tested once more before it goes live. That test changes nothing.'

  it('leads with the result, then what failed: code’s grade first and the AI’s note after it, as help', () => {
    const view = simulated as DraftedWorkflowView
    const words = text(card(view))
    const lead = SIMULATED_LEAD
    expect(words).toContain(lead)
    const failed = view.simulation!.cases.find((c) => c.verdict === 'failed')!
    const at = (s: string) => words.indexOf(s)
    expect(at(lead)).toBeLessThan(at('Failed Source can’t be found'))
    expect(at('Failed Source can’t be found')).toBeLessThan(at(`Expected: ${failed.expected}`))
    expect(at(`Expected: ${failed.expected}`)).toBeLessThan(at(`What happened: ${failed.happened}`))
    expect(at(`What happened: ${failed.happened}`)).toBeLessThan(at(`The AI’s note: ${failed.note!}`))
    expect(words).toContain('A failed case doesn’t stop it. You decide.')
    expect(words).toContain(STILL_TESTS)
  })

  it('keeps the Deploy to live words off a card with no Deploy to live button, and the step line says nothing ran', () => {
    const html = card({ ...(ready as DraftedWorkflowView), can_deploy: false })
    expect(buttons(html)).not.toContain('Send for approval')
    expect(text(html)).not.toContain(STILL_TESTS)
    expect(html).not.toContain('Not reached yet')
  })

  it('shows a case no block could play as Not tried, never as passed', () => {
    const words = text(card(simulated as DraftedWorkflowView))
    expect(words).toContain('Not tried Source too slow')
    expect(words).not.toContain('Passed Source too slow')
    expect(words).toContain('Passed Normal run')
  })

  it('names only the block practice didn’t run, never HTTP Request or Code', () => {
    const view = simulated as DraftedWorkflowView
    const why = 'No practice system stands in for it, so practice used a stand-in answer.'
    const block = (name: string, kind: 'other') => ({ name, kind, badge: 'n8n' as const, tag: null, next: [] })
    const blocks = [...view.blocks, block('Call the API', 'other'), block('Tidy the data', 'other'), block('Append to sheet', 'other')]
    const cases = view.simulation!.cases.filter((c) => c.verdict === 'passed')
    const sim = { ...view.simulation!, tried: cases.length, passed: cases.length, cases, not_tried: [{ block: 'Append to sheet', why }] }
    const words = text(card({ ...view, blocks, simulation: sim }))
    expect(words).toContain(`Not every step was tried: “Append to sheet” never ran. Checked on practice copies: all ${String(cases.length)} cases passed.`)
    expect(words).toContain(`Practice didn’t run “Append to sheet”. ${why}`)
    expect(words).not.toMatch(/(tried|run)[^.]*(Call the API|Tidy the data|HTTP Request|Code)/)
  })

  const PASSED = (): DraftedWorkflowView => {
    const view = simulated as DraftedWorkflowView
    const cases = view.simulation!.cases.filter((c) => c.verdict === 'passed')
    return { ...view, simulation: { ...view.simulation!, tried: cases.length, passed: cases.length, cases, not_tried: [] } }
  }

  /** ADR 0066, point 2: a draft has one button. Test run is gone, and a practice result never blocks a deploy. */
  describe('the one button', () => {
    it('is Send for approval once every case passed and every step ran, the only main button, and there is no Test run', () => {
      const html = card(PASSED())
      expect(buttons(html).slice(-2)).toEqual(['Send for approval', 'Discard'])
      expect(buttons(html)).not.toContain('Test run')
      expect(html.match(/class="[^"]*_primary_[^"]*"/g)?.length).toBe(1)
    })

    it('is Change when a case failed and no fix is offered, with Send anyway in More and nothing sent, so a result never blocks a deploy', () => {
      const html = card(simulated as DraftedWorkflowView)
      expect(buttons(html)).toEqual(['Edit in the sandbox', 'Change', 'More', 'Discard'])
      expect(buttons(html)).not.toContain('Send for approval')
      expect(text(html)).toMatch(/Check failed at [^.]+\./)
      expect(html.match(/class="[^"]*_primary_[^"]*"/g)?.length).toBe(1)
    })

    it('offers no Send anyway while the platform says it can’t deploy, since it skips only the practice result (amended 13 Dec, point 3)', () => {
      const html = card({ ...(simulated as DraftedWorkflowView), can_deploy: false, why_not_deploy: 'Only an Operator can deploy this.' })
      expect(buttons(html)).not.toContain('More')
    })

    it('is Fix it, not Refine it, when a case failed and a fix is offered, and the section keeps its words', () => {
      const view = { ...(simulated as DraftedWorkflowView), refinement: { state: 'offered' as const, said: 'A case failed. I can change the draft where it failed.', rounds: [], revision: null, ends_by: null, can_start: true } }
      const html = card(view)
      expect(buttons(html)).toEqual(['Ask for a change', 'Edit in the sandbox', 'Fix it', 'More', 'Discard'])
      expect(buttons(html)).not.toContain(REFINE_IT)
      expect(text(html)).toContain(REFINE_NEVER)
    })

    it('is Deploy to live, and More says Deploy anyway, while approval is off', () => {
      expect(buttons(card({ ...PASSED(), approval_off: true })).slice(-2)).toEqual(['Deploy to live', 'Discard'])
      expect(buttons(card({ ...(simulated as DraftedWorkflowView), approval_off: true }))).toContain('More')
    })

    it('is never shown dead: not while a try is going, or where the draft can’t be deployed yet', () => {
      expect(buttons(card({ ...(simulating as DraftedWorkflowView) }))).not.toContain('Test run')
      expect(buttons(card({ ...PASSED(), can_deploy: false, why_not_deploy: 'Fix 1 check first' }))).not.toContain('Send for approval')
    })
  })

  it('names the blocks no case could try', () => {
    const view = simulated as DraftedWorkflowView
    const sim = { ...view.simulation!, not_tried: [{ block: 'Post the notice', why: 'It calls a real address, so practice used a stand-in answer.' }] }
    const words = text(card({ ...view, simulation: sim }))
    expect(words).toContain('Not every step was tried: “Post the notice” never ran. Checked on practice copies: 1 of 6 cases failed, 1 not tried.')
    expect(words).toContain('Practice didn’t run “Post the notice”. It calls a real address, so practice used a stand-in answer.')
    expect(words, 'MOCK is a Jira project key').not.toMatch(/[Ss]imulation|\bmock|[Pp]inned|Not tried in any case/)
  })

  it('says so while it runs, with each case’s time limit, and claims no result', () => {
    const words = text(card(simulating as DraftedWorkflowView))
    expect(words).toContain('Trying it on practice copies. Each case can take up to 2 minutes.')
    expect(words).not.toContain('passed')
    expect(words).not.toContain(STILL_TESTS)
  })

  it('says simulation isn’t available here where there is no simulation n8n, and claims no result', () => {
    const words = text(card(ready as DraftedWorkflowView))
    expect(words).toContain('Practice copies aren’t set up here.')
    expect(words).toContain(STILL_TESTS)
    expect(words).not.toContain('Tried')
    expect(words).not.toContain('Trying it')
  })

  it('says why nothing was tried, and offers Try again only to whoever can start it, never a dead button', () => {
    const view = simulated as DraftedWorkflowView
    const notRun = { ...view.simulation!, state: 'not_run' as const, tried: 0, passed: 0, cases: [], said: 'The practice copies didn’t answer, so nothing was tried.', can_try_again: true }
    const html = card({ ...view, simulation: notRun })
    expect(text(html)).toContain('The practice copies didn’t answer, so nothing was tried.')
    expect(buttons(html), 'nothing was tried, so nothing is sent: Try again is the one button').toContain('Try again')
    expect(buttons(html)).not.toContain('Send for approval')
    expect(text(html)).toContain('The practice copies didn’t answer, so nothing was tried.')
    const bob = card({ ...view, simulation: { ...notRun, can_try_again: false } })
    expect(buttons(bob)).not.toContain('Try again')
    expect(bob).not.toContain('disabled')
  })

  it('never shows running past the limit: it says it didn’t finish, with Try again', () => {
    const view = simulating as DraftedWorkflowView
    const html = card({ ...view, simulation: { ...view.simulation!, state: 'not_finished', can_try_again: true } })
    expect(text(html)).toContain('It didn’t finish on practice copies in time, so there is no result.')
    expect(text(html)).not.toContain('Trying it')
    expect(buttons(html)).toContain('Try again')
  })

  it('says a revision was never tried, and sends it through the one button, which tries it first, with no Try it now beside it', () => {
    const view = simulating as DraftedWorkflowView
    const never = { ...view.simulation!, state: 'not_started' as const, started_at: null, can_try_again: true }
    const html = card({ ...view, simulation: never })
    expect(text(html)).toContain('Not tried on practice copies yet.')
    expect(buttons(html)).toContain('Send for approval')
    expect(buttons(html)).not.toContain('Try it now')
    expect(buttons(html)).not.toContain('Try again')
  })

  it('says a revision still needing a setting will be tried once every setting is filled, never not available and never running', () => {
    const html = card(question as DraftedWorkflowView)
    const words = text(html)
    expect(words).toContain('It will be tried on practice copies once every setting is filled.')
    expect(words).not.toContain('isn’t available')
    expect(words).not.toContain('Trying it')
    expect(html).not.toContain('role="status" data-simulation')
    expect(buttons(html)).not.toContain('Try it now')
  })
})

describe('refining the drafted card’s Check (ADR 0054, section 7, PR 8)', () => {
  const view = simulated as DraftedWorkflowView
  const refinement = (over: Partial<RefinementView>): RefinementView => ({ state: 'offered', said: 'A case failed on practice systems. I can change the draft where it failed and try it again.', rounds: [], revision: null, ends_by: null, can_start: true, ...over })
  const with_ = (over: Partial<RefinementView>) => card({ ...view, refinement: refinement(over) })

  it('offers Refine it to whoever can start it, after the result, and says nothing turns on', () => {
    const html = with_({})
    const words = text(html)
    expect(words).toContain(SIMULATED_LEAD)
    expect(words.indexOf(SIMULATED_LEAD)).toBeLessThan(words.indexOf('A case failed on practice systems.'))
    expect(words).toContain(REFINE_NEVER)
    expect(buttons(html), 'the failed case’s one button is Fix it, so the section has no second').toContain('Fix it')
    expect(buttons(html)).not.toContain(REFINE_IT)
  })

  it('never shows a dead button: no Refine it for someone who can’t start it', () => {
    const html = with_({ can_start: false })
    expect(buttons(html)).not.toContain(REFINE_IT)
    expect(html).not.toContain('disabled')
  })

  it('says refining isn’t turned on here after the result, in place of Refine it, where it would be offered', () => {
    const html = with_({ state: 'off', said: 'Refining isn’t turned on here.', can_start: false })
    const words = text(html)
    expect(words).toContain(SIMULATED_LEAD)
    expect(words.indexOf(SIMULATED_LEAD)).toBeLessThan(words.indexOf('Refining isn’t turned on here.'))
    expect(words).not.toContain(REFINE_NEVER)
    expect(buttons(html)).not.toContain(REFINE_IT)
    expect(buttons(html), 'no fix is offered, so the one button is Change').toContain('Change')
  })

  it('says so while it refines, with each round as code counted it, and no button', () => {
    const html = with_({ state: 'refining', said: 'Refining it on practice systems.', rounds: [{ round: 1, passed: 1, scenarios: 2 }], can_start: false })
    expect(text(html)).toContain('Refining it on practice systems. Round 1: 1 of 2 cases passed.')
    expect(html).toContain('role="status"')
    expect(buttons(html)).not.toContain(REFINE_IT)
  })

  it('shows a refined draft and a refinement that gave up in the platform’s own words', () => {
    expect(text(with_({ state: 'refined', said: 'Refined on practice systems in 1 round. It’s checked again like any draft.', revision: 3, can_start: false }))).toContain('Refined on practice systems in 1 round.')
    const gaveUp = text(with_({ state: 'gave_up', said: 'I couldn’t refine it. A change didn’t make more cases pass or get further.', can_start: false }))
    expect(gaveUp).toContain('I couldn’t refine it. A change didn’t make more cases pass or get further.')
  })

  it('keeps reading the card while it refines', () => {
    expect(stillMoving({ ...view, refinement: refinement({ state: 'refining', can_start: false }) })).toBe(true)
    expect(stillMoving({ ...view, refinement: refinement({ state: 'gave_up', can_start: false }) })).toBe(false)
  })

  it('words each round plainly', () => {
    expect(roundWords({ round: 2, passed: 1, scenarios: 1 })).toBe('Round 2: 1 of 1 case passed.')
  })
})

describe('Build it with any n8n block', () => {
  const ANY_BLOCK = 'Build it with any n8n block'
  const cantWith = (words: string | null): CantReply => ({ ...(cant as CantReply), draft_words: words })
  const partWith = (words: string | null): PartReply => ({ ...(part as PartReply), draft_words: words })
  const cardWith = (words: string | null): SetupCardReply => ({ ...(setupCard as SetupCardReply), similar: null, draft_words: words })
  const draw = (reply: PlannerReply, me?: Me) => render(<Answer reply={reply} typed="x" page={PAGE} />, me ? { me } : {})
  const link = (html: string) => [...html.matchAll(/<button\b([^>]*)>([^<]*)<\/button>/g)].find((m) => m[2] === ANY_BLOCK)?.[1] ?? null

  it('shows for an Operator as a quiet link on a set-up card, a part card and a can’t answer that carry words to draft', () => {
    for (const reply of [cardWith(WORDS), partWith(WORDS), cantWith(WORDS)]) {
      const html = draw(reply)
      expect(buttons(html)).toContain(ANY_BLOCK)
      expect(link(html)).toMatch(/class="[^"]*linkButton/)
    }
  })

  it('replaces Draft it as an n8n workflow and its note, so the person never picks a path', () => {
    for (const reply of [cardWith(WORDS), partWith(WORDS), cantWith(WORDS)]) {
      const html = draw(reply)
      expect(buttons(html)).not.toContain('Draft it as an n8n workflow')
      expect(text(html)).not.toContain('safety checker')
    }
  })

  it('sits on the card, so it goes when the card does, as once it is no longer the live one', () => {
    for (const reply of [cardWith(WORDS), partWith(WORDS)]) {
      expect(buttons(draw(reply))).toContain(ANY_BLOCK)
      const gone = render(
        <CardLive.Provider value={false}>
          <Answer reply={reply} typed="x" page={PAGE} />
        </CardLive.Provider>,
      )
      expect(buttons(gone)).not.toContain(ANY_BLOCK)
    }
  })

  it('never shows without words to draft, or for someone who is not an Operator', () => {
    expect(buttons(draw(cantWith(null)))).not.toContain(ANY_BLOCK)
    expect(buttons(draw(partWith(null)))).not.toContain(ANY_BLOCK)
    expect(buttons(draw(cardWith(null)))).not.toContain(ANY_BLOCK)
    expect(buttons(draw(cantWith(WORDS), BOB))).not.toContain(ANY_BLOCK)
  })

  it('shows the drafted workflow card for a draft the Planner started, and the refusal words when it did not', () => {
    const started: PlannerReply = { trace_id: null, answer: 'draft_started', drafted_id: 'dw_01JDRAFTRELEASE', refused: null, parts: [] }
    const html = render(<Answer reply={started} typed="x" page={PAGE} />, { view: ready as DraftedWorkflowView })
    expect(text(html)).toContain('Release check')
    expect(render(<Answer reply={{ ...started, drafted_id: null, refused: 'Only an Operator can draft.' }} typed="x" page={PAGE} />)).toBe('')
  })
})

describe('the deploy approval page', () => {
  it('hides the Settings and checks headings when the report has nothing for them', () => {
    const base = bobSetUp as DeployApprovalView
    const empty: DeployApprovalView = { ...base, report: { ...base.report, settings: [], fixed: [], passed: [] } }
    const shown = text(render(<DeployApproval view={empty} />))
    expect(shown).not.toContain('Settings')
    expect(shown).not.toContain('What the platform added and checked')
    const one: DeployApprovalView = { ...empty, report: { ...empty.report, passed: [{ rule: 'r', words: 'No write runs without approval.' }] } }
    const some = text(render(<DeployApproval view={one} />))
    expect(some).toContain('What the platform added and checked')
    expect(some).not.toContain('Settings')
  })

  it('lets an Approver who may decide approve or decline, with the report’s words', () => {
    const html = render(<DeployApproval view={bobSetUp as DeployApprovalView} />)
    expect(text(html)).toContain('Release check')
    expect(text(html)).toContain('Waiting for approval')
    expect(buttons(html)).toEqual(expect.arrayContaining(['Approve and deploy', 'Decline']))
  })

  it('folds what it reads and changes under Details', () => {
    const view = bobSetUp as DeployApprovalView
    const html = render(<DeployApproval view={view} />)
    const shown = text(html)
    expect(shown).toContain('What it reads and changes')
    for (const write of view.writes) expect(shown).toContain(`“${write.block}” ${write.words}.`)
    expect(html, 'the decision is in view, the rest is one fold').toMatch(/<details[\s\S]*Details[\s\S]*What it reads and changes/)
    expect(shown).not.toMatch(/More details|\bExplain\b|Step by step/)
  })

  it('shows each setting with where it came from, the key for each write block, a guess marked as guessed, and code’s checks, under Details', () => {
    const base = bobSetUp as DeployApprovalView
    const key: ExplainSetting = { label: [{ text: 'Write key for ', quoted: false }, { text: 'Close it', quoted: true }], value: [{ text: 'GitLab ops', quoted: true }], mark: 'filled', said: 'Chosen by Alice' }
    const guess: ExplainSetting = { label: [{ text: 'The Jira project', quoted: true }], value: [{ text: 'MOCK', quoted: true }], mark: 'guessed', said: 'Guessed, and can be changed' }
    const view: DeployApprovalView = { ...base, report: { ...base.report, settings: [key, guess] } }
    const html = render(<DeployApproval view={view} />)
    const shown = text(html)
    expect(shown).toContain('Settings')
    expect(shown, 'the key the write block uses, and who chose it').toContain('Write key for “Close it” “GitLab ops” Chosen by Alice')
    expect(shown).toContain('The Jira project” “MOCK” Guessed, and can be changed')
    expect(html, 'a guess is marked, never shown as given').toMatch(/data-mark="guessed"[^>]*>Guessed, and can be changed</)
    expect(shown).toContain('What the platform added and checked')
    expect(shown).toContain('Added by the platform')
    for (const fixed of base.report.fixed) expect(shown).toContain(fixed.words)
    expect(shown).toContain('Passed')
    for (const passed of base.report.passed) expect(shown).toContain(passed.words)
    expect(shown.indexOf('Details')).toBeLessThan(shown.indexOf('Settings'))
    expect(shown.indexOf('Settings')).toBeLessThan(shown.indexOf('What the platform added and checked'))
  })

  it('gives the person who asked for it the reason in place of Approve and deploy and Decline', () => {
    const html = render(<DeployApproval view={carolSetUp as DeployApprovalView} />)
    expect(text(html)).toContain('You can’t approve it. You asked for it, changed it, answered its questions or sent it.')
    expect(text(html)).toContain('Waiting for approval')
    expect(buttons(html)).not.toContain('Approve and deploy')
    expect(buttons(html)).not.toContain('Decline')
  })

  it('gives the way to the workflow once it is live', () => {
    const base = bobSetUp as DeployApprovalView
    const done: DeployApprovalView = { ...base, card: { ...base.card, state: 'approved' }, approval: { ...base.approval, status: 'approved', decided_by: 'Bob' }, you_can_decide: false, deploy: { ...base.deploy!, state: 'on', approved_by: 'Bob', use_case_id: 'uc_01JDRAFTRELEASE' } }
    const html = render(<DeployApproval view={done} />)
    expect(buttons(html)).toContain('Open it')
  })
})
