import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { ApiProvider } from '../../api/context'
import { fixKey, startedKey } from '../../api/fixQueries'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { FixView } from '../../api/types'
import { FixSection } from './FixPanel'
import type { FixState } from './runModel'

const scope = createDevSession(null).cacheScope()
const ASKED = Date.parse('2026-11-04T02:20:00Z')
const ENDS = ASKED + 20 * 60_000
const BEFORE = ENDS - 1

const fix = (over: Partial<FixState> = {}): FixState => ({ id: 'fix_01FIRST', agents: [], ended: null, endsBy: ENDS as FixState['endsBy'], rounds: [], why: null, spent: null, ...over })
const view = (over: Partial<FixView> = {}): FixView => ({
  fix_id: 'fix_01FIRST',
  run_id: 'run_01JB9',
  use_case_id: 'uc_01JB9',
  name: 'Release check',
  state: 'waiting',
  said: 'Waiting for approval. Nothing changes until an Approver approves it.',
  asked_by: 'alice',
  asked_by_name: 'Alice',
  ends_by: new Date(ENDS).toISOString(),
  approval_id: 'apr_01A',
  question: null,
  can_deploy: false,
  why_not_deploy: null,
  approval_off: false,
  can_discard: false,
  ...over,
})

interface Given {
  readonly fix?: FixState | null
  readonly view?: FixView
  readonly operator?: boolean
  readonly next?: 'retry' | 'report' | undefined
  readonly offer?: { can: boolean; why_not: string | null; instead?: 'change' | null } | null
  readonly started?: FixView
  readonly approverId?: string | null
  readonly now?: number
  readonly stopped?: string
}

function draw(given: Given = {}): string {
  const queryClient = new QueryClient()
  queryClient.setQueryData(['me', scope], OPERATOR)
  queryClient.setQueryData(keys.useCaseChange(scope, 'uc_01JB9'), { use_case_id: 'uc_01JB9', sandbox: 'available', can_change: true, why_not: null, change: null })
  if (given.view) queryClient.setQueryData(fixKey(scope, given.view.fix_id), given.view)
  if (given.started) queryClient.setQueryData(startedKey(scope, 'run_01JB9'), given.started)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <FixSection
            runId="run_01JB9"
            useCaseId="uc_01JB9"
            fix={given.fix === undefined ? null : given.fix}
            operator={given.operator ?? true}
            next={'next' in given ? given.next : 'report'}
            offer={'offer' in given ? given.offer : CAN}
            approverId={given.approverId ?? null}
            now={given.now ?? BEFORE}
            stopped={given.stopped ?? STOPPED}
          />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const STOPPED = "“Keep the number” failed in n8n: 'note' expects a number but we got 'R900099'."
const CAN = { can: true, why_not: null }
const OPERATOR = { id: 'alice', display: 'Alice', roles: ['operator', 'admin'], on_list: true }
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))
const links = (html: string) => [...html.matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/g)].map((m) => [m[1], text(m[2] ?? '')])

describe('the button on a stopped run', () => {
  it('shows Fix it for me to an Operator, with what it does and does not do', () => {
    const html = draw()
    expect(buttons(html)).toEqual(['Fix it for me'])
    expect(text(html)).toContain('Nothing changes until it is deployed to live.')
  })

  it('shows an Approver why they can’t, and no button', () => {
    const html = draw({ operator: false })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toBe('An Operator can ask for a fix.')
  })

  it('shows an Operator the platform’s reason when a fix can’t start, with no dead button', () => {
    const html = draw({ offer: { can: false, why_not: 'A fix for this workflow is already under way.' } })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toBe('A fix for this workflow is already under way.')
  })

  it('says Fix it for me isn’t turned on here in place of the button, and nothing before the platform has said', () => {
    const html = draw({ offer: { can: false, why_not: 'Fix it for me isn’t turned on here.' } })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toBe('Fix it for me isn’t turned on here.')
    expect(draw({ offer: null })).toBe('')
  })

  it('says why a fix can’t help beside Retry, with no button (walk 8, S1a-15)', () => {
    const offer = { can: false, why_not: 'The cause isn’t in the workflow’s own settings or wiring, so a fix can’t help.' }
    const html = draw({ next: 'retry', offer })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain(offer.why_not)
    expect(draw({ next: 'retry', offer, operator: false })).toBe('')
  })

  it('offers the sandbox step in its place when a fix can’t change the cause, and says why (W9d)', () => {
    const offer = { can: false, why_not: 'A fix can’t change a block’s code. Change it through a sandbox copy instead.', instead: 'change' as const }
    for (const next of ['retry', 'report'] as const) {
      const html = draw({ next, offer })
      expect(buttons(html)).toEqual(['Change it (opens in a new tab)'])
      expect(links(html), 'Change it opens the sandbox copy, never the workflow page it started from').toEqual([])
      expect(text(html)).toContain(offer.why_not)
    }
    expect(draw({ next: 'retry', offer, operator: false })).toBe('')
  })

  it('offers Fix it for me beside Retry when the platform says a fix can start (walk 7)', () => {
    expect(draw({ next: 'retry' })).toContain('Fix it for me')
  })

  it('hides the button once the press was answered, before the run’s own event arrives', () => {
    const started = view({ state: 'drafting', said: 'Drafting a fix. Nothing changes until it is deployed to live.', approval_id: null })
    const html = draw({ started })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toBe('Drafting a fix. Nothing changes until it is deployed to live.')
  })
})

describe('progress under the stop', () => {
  it('says drafting from the activity until the platform answers, with no button', () => {
    const html = draw({ fix: fix() })
    expect(text(html)).toContain('Drafting a fix.')
    expect(buttons(html)).toEqual([])
  })

  it('says a ready fix waits for a yes in the platform’s words, with a way to the approval', () => {
    const html = draw({ fix: fix({ ended: 'proposed' }), view: view() })
    expect(text(html)).toContain('Waiting for approval. Nothing changes until an Approver approves it.')
    expect(links(html)).toEqual([['/deploy-approvals/apr_01A', 'Open the approval']])
    expect(buttons(html)).toEqual([])
  })

  it('gives an Approver who didn’t ask for it Review the fix as the one main button, and the person who asked the plain link', () => {
    const ready = { fix: fix({ ended: 'proposed' }), view: view(), operator: false }
    expect(links(draw({ ...ready, approverId: 'bob' }))).toEqual([['/deploy-approvals/apr_01A', 'Review the fix']])
    expect(draw({ ...ready, approverId: 'bob' })).toMatch(/<a [^>]*class="[^"]*primary/)
    expect(links(draw({ ...ready, approverId: 'alice' }))).toEqual([['/deploy-approvals/apr_01A', 'Open the approval']])
  })

  it('shows Deploy to live on a fix the platform lets this person deploy, and the platform’s reason in its place when it does not', () => {
    const ready = view({ state: 'ready', said: 'The fix is ready. Deploy it to live to try it with a test run, which writes nothing.', can_deploy: true })
    const proposed = fix({ ended: 'proposed' })
    expect(buttons(draw({ fix: proposed, view: ready }))).toEqual(['Deploy to live'])
    expect(text(draw({ fix: proposed, view: ready }))).not.toContain('Approval is off')
    const reason = 'Only an Operator can deploy this fix.'
    const cannot = draw({ fix: proposed, view: { ...ready, can_deploy: false, why_not_deploy: reason }, operator: false })
    expect(buttons(cannot)).toEqual([])
    expect(text(cannot)).toContain(reason)
  })

  it('lists the checks before deploy on a fix, with Fix 1 check first in the button’s place', () => {
    const slack = { state: 'not_added', words: 'Slack isn’t added yet, so the workflow can’t reach it.', system: 'Slack', system_id: 'slack', setting: null } as const
    const ready = view({ state: 'ready', can_deploy: false, why_not_deploy: 'Fix 1 check first', checks: [slack, { state: 'passed', words: 'Jira project MOCK found', system: 'Jira', system_id: null, setting: null }] })
    const html = draw({ fix: fix({ ended: 'proposed' }), view: ready })
    expect(text(html)).toContain('Checks before deploy')
    expect(text(html)).toContain('Jira project MOCK found')
    expect(text(html)).toContain('Fix 1 check first')
    expect(buttons(html)).toEqual(['Add Slack'])
    expect(text(draw({ fix: fix({ ended: 'proposed' }), view: view({ state: 'ready', can_deploy: true }) }))).not.toContain('Checks before deploy')
  })

  it('says approval is off beside Deploy to live while the switch is off', () => {
    const ready = view({ state: 'ready', can_deploy: true, approval_off: true })
    const html = draw({ fix: fix({ ended: 'proposed' }), view: ready })
    expect(buttons(html)).toEqual(['Deploy to live'])
    expect(text(html)).toContain('Approval is off, so it goes live as soon as you deploy it.')
  })

  it('shows Deploy to live on a fix an Approver approved before it existed, and says nothing about Turn back on', () => {
    const approved = view({ state: 'approved', said: 'An Approver approved it. Deploy it to live to try the fix with a test run, which writes nothing.', can_deploy: true })
    const html = draw({ fix: fix({ ended: 'proposed' }), view: approved })
    expect(buttons(html)).toEqual(['Deploy to live'])
    expect(text(html).toLowerCase()).not.toContain('turn back on')
  })

  it('shows the real test run, then each result in the platform’s words', () => {
    const states: [FixView['state'], string][] = [
      ['testing', 'Trying the fix with a test run, which writes nothing.'],
      ['on', 'The fix passed its test run, so the workflow is back on with it.'],
      ['test_failed', 'The test run stopped, so the fix wasn’t turned on. The workflow stays as it was.'],
      ['declined', 'An Approver said no, so the fix never went live. The workflow stays as it was.'],
    ]
    for (const [state, said] of states) {
      const html = draw({ fix: fix({ ended: 'proposed' }), view: view({ state, said }) })
      expect(text(html)).toContain(said)
      expect(buttons(html)).toEqual(state === 'declined' ? ['Fix it for me'] : [])
    }
  })

  it('says what to do after a failed test run, with the way to the workflow, and no button for anything unbuilt', () => {
    const failed = draw({ fix: fix({ ended: 'proposed' }), view: view({ state: 'test_failed', said: 'The test run stopped, so the fix wasn’t turned on. The workflow stays as it was.' }) })
    expect(text(failed)).toContain('Open the workflow and change it yourself, or report this to support.')
    expect(links(failed)).toEqual([['/workflows/uc_01JB9', 'Open the workflow']])
    expect(buttons(failed)).toEqual([])
  })

  it('says a fix that ran out of time is over, and offers no spinner', () => {
    const html = draw({ fix: fix(), now: ENDS })
    expect(text(html)).not.toContain('Drafting')
    expect(text(html)).toContain('I couldn’t fix this. Here’s the cause and what I tried.')
    expect(text(html)).toContain('I reached the time limit for one fix.')
  })
})

describe('the hand-back card', () => {
  const back = fix({
    ended: 'handed_back',
    why: 'no_progress' as const,
    rounds: ['Round 1: 0 of 3 scenarios passed.', 'Round 2: 0 of 3 scenarios passed, no better than before.'],
  })

  it('says the team lead’s sentence, why it stopped and each round it tried', () => {
    const words = text(draw({ fix: back, view: view({ state: 'handed_back', said: "I couldn’t fix this. Here’s the cause and what I tried." }) }))
    expect(words).toContain('I couldn’t fix this. Here’s the cause and what I tried.')
    expect(words).toContain('A round made no progress.')
    expect(words).toContain('Round 1: 0 of 3 scenarios passed.')
    expect(words).toContain('Round 2: 0 of 3 scenarios passed, no better than before.')
    expect(words).not.toContain('Nothing was changed.')
  })

  const unconfirmed = fix({ ended: 'handed_back', why: 'no_cause' })

  it('keeps the message the run stopped with beside a cause that couldn’t be confirmed', () => {
    const said = `The cause couldn’t be confirmed. The run stopped with this message: ${STOPPED}`
    expect(text(draw({ fix: unconfirmed, view: view({ state: 'handed_back', why_handed_back: 'The cause couldn’t be confirmed.' }) }))).toContain(said)
    expect(text(draw({ fix: unconfirmed })), 'before the platform answers about the fix').toContain(said)
    expect(text(draw({ fix: unconfirmed, stopped: '' })), 'a stop with no words').not.toContain('this message')
  })

  it('never says n8n reported a missing field, which the platform found', () => {
    const missing = 'In “Keep the number”, the field “note” is missing from what “Read it” passed on.'
    const words = text(draw({ fix: unconfirmed, stopped: missing }))
    expect(words).toContain(`The run stopped with this message: ${missing}`)
    expect(words).not.toContain('n8n')
  })

  it('cuts a long text the message quotes', () => {
    const quoted = `{"id":1,"body":"${'A long note. '.repeat(40)}"}`
    const words = text(draw({ fix: unconfirmed, stopped: `“Keep the number” failed in n8n: 'note' expects a number but we got '${quoted}'.` }))
    expect(words).toContain("“Keep the number” failed in n8n: 'note' expects a number but we got")
    expect(words).toContain('A long note…')
    expect(words).not.toContain(quoted)
  })

  it('leaves the message out where the platform says why itself', () => {
    expect(text(draw({ fix: back, view: view({ state: 'handed_back' }) }))).not.toContain('this message')
  })

  it('says what the person can do next, and links the workflow', () => {
    const html = draw({ fix: back, view: view({ state: 'handed_back', approval_id: null }) })
    expect(text(html)).toContain('Open the workflow and change it yourself, or report this to support.')
    expect(links(html)).toEqual([['/workflows/uc_01JB9', 'Open the workflow']])
  })

  it('asks the one setting a fix never changes, with a button for each choice and one to type', () => {
    const question = {
      setting: 'repo',
      key: 'GitHub',
      words: 'Which repository should it read?',
      choices: [{ value: 'fastapi/fastapi', label: 'fastapi/fastapi' }],
      typed: 'Type another',
      waits: null,
    }
    const html = draw({ fix: back, view: view({ state: 'handed_back', approval_id: null, question }) })
    expect(text(html)).toContain('GitHub')
    expect(text(html)).toContain('Which repository should it read?')
    expect(buttons(html)).toEqual(['fastapi/fastapi', 'Type another'])
  })

  it('shows why it can’t be answered now, with no button for it', () => {
    const question = { setting: 'repo', key: 'GitHub', words: 'Which repository should it read?', choices: [], typed: null, waits: 'Waiting for an Operator to add a key' }
    const html = draw({ fix: back, view: view({ state: 'handed_back', approval_id: null, question }) })
    expect(text(html)).toContain('Waiting for an Operator to add a key')
    expect(buttons(html)).toEqual([])
  })

  it('shows someone who can’t answer a note in place of the buttons', () => {
    const question = { setting: 'repo', key: 'GitHub', words: 'Which repository should it read?', choices: [{ value: 'a/b', label: 'a/b' }], typed: 'Type another', waits: null }
    const html = draw({ fix: back, view: view({ state: 'handed_back', approval_id: null, question }), operator: false })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('Which repository should it read?')
    expect(text(html)).toContain('An Operator answers this.')
  })

  it('doesn’t offer another fix after a hand-back', () => {
    expect(buttons(draw({ fix: back, view: view({ state: 'handed_back', approval_id: null }) }))).toEqual([])
  })
})

describe('what a fix spent on AI models (walk 8)', () => {
  it('says it in one plain line once the fix ended, after its next step and before Discard', () => {
    const ready = view({ state: 'ready', can_deploy: true, can_discard: true })
    const html = draw({ fix: fix({ ended: 'proposed', spent: { calls: 4, dollars: 0.0312 } }), view: ready })
    expect(text(html)).toContain('This fix made 4 AI model calls, costing about $0.03.')
    expect(text(html).indexOf('Deploy to live')).toBeLessThan(text(html).indexOf('This fix made'))
    expect(text(html).indexOf('This fix made')).toBeLessThan(text(html).lastIndexOf('Discard'))
  })

  it('says it on a hand-back too, with one call and a cost under a cent', () => {
    const back = fix({ ended: 'handed_back', why: 'no_progress', spent: { calls: 1, dollars: 0.004 } })
    expect(text(draw({ fix: back, view: view({ state: 'handed_back', approval_id: null }) }))).toContain('This fix made 1 AI model call, costing less than $0.01.')
  })

  it('says nothing while the fix runs, or when its end didn’t count it', () => {
    expect(text(draw({ fix: fix(), view: view({ state: 'drafting' }) }))).not.toContain('AI model call')
    expect(text(draw({ fix: fix({ ended: 'proposed' }), view: view() }))).not.toContain('AI model call')
  })
})

describe('Discard on a fix', () => {
  const proposed = fix({ ended: 'proposed' })

  it('sits last among a ready fix’s buttons when the platform says it can be discarded', () => {
    const ready = view({ state: 'ready', can_deploy: true, can_discard: true })
    expect(buttons(draw({ fix: proposed, view: ready }))).toEqual(['Deploy to live', 'Discard'])
  })

  it('stays on a fix that waits for approval, since discarding withdraws the approval', () => {
    const html = draw({ fix: proposed, view: view({ can_discard: true }) })
    expect(buttons(html)).toEqual(['Discard'])
    expect(links(html)).toEqual([['/deploy-approvals/apr_01A', 'Open the approval']])
  })

  it('is not there when the platform says no, and never as a dead button', () => {
    expect(buttons(draw({ fix: proposed, view: view({ state: 'ready', can_deploy: true, can_discard: false }) }))).toEqual(['Deploy to live'])
    expect(buttons(draw({ fix: proposed, view: view({ can_discard: false }) }))).toEqual([])
  })

  it('shows what the platform says once the fix was discarded, with no Discard left', () => {
    const said = 'Discarded by Alice. The workflow stays as it was.'
    const html = draw({ fix: proposed, view: view({ state: 'dropped', said, can_discard: false, approval_id: null }) })
    expect(text(html)).toContain(said)
    expect(buttons(html)).not.toContain('Discard')
  })
})
