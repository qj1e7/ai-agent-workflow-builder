import { describe, expect, it } from 'vitest'
import type { FixView } from '../../api/types'
import { askFix, fixLeads, sureDiscardFix, fixLine, fixStageOf, HAND_BACK_WORDS, handedBackWords, ONLY_OPERATORS, TIME_LIMIT } from './fixCard'
import type { FixState } from './runModel'

const ASKED = Date.parse('2026-11-04T02:20:00Z')
const ENDS = ASKED + 20 * 60_000
const BEFORE = ENDS - 1
const STOPPED = '“Keep the number” failed in n8n: Wrong type.'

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

describe('where a fix stands', () => {
  it('has no stage before anyone asks', () => {
    expect(fixStageOf(null, undefined, BEFORE)).toBeNull()
  })

  it('reads the events until the platform answers', () => {
    expect(fixStageOf(fix(), undefined, BEFORE)).toBe('drafting')
    expect(fixStageOf(fix({ ended: 'proposed' }), undefined, BEFORE)).toBe('ready')
    expect(fixStageOf(fix({ ended: 'handed_back' }), undefined, BEFORE)).toBe('handed_back')
  })

  it('takes the platform’s state once it answers, for the same fix only', () => {
    expect(fixStageOf(fix({ ended: 'proposed' }), view({ state: 'approved' }), BEFORE)).toBe('approved')
    expect(fixStageOf(fix({ ended: 'proposed' }), view({ state: 'testing' }), BEFORE)).toBe('testing')
    expect(fixStageOf(fix({ ended: 'proposed' }), view({ state: 'ready' }), BEFORE)).toBe('ready')
    expect(fixStageOf(fix({ ended: 'proposed' }), view({ fix_id: 'fix_01OTHER', state: 'on' }), BEFORE)).toBe('ready')
  })

  it('reads as ended, never as spinning, once the twenty minutes are up', () => {
    expect(fixStageOf(fix(), undefined, ENDS)).toBe('handed_back')
    expect(fixStageOf(fix(), view({ state: 'drafting' }), ENDS)).toBe('handed_back')
    expect(fixStageOf(fix({ ended: 'proposed' }), view({ state: 'waiting' }), ENDS)).toBe('waiting')
  })
})

describe('the sentence under the stop', () => {
  it('is the platform’s own once it answers, and the activity’s until then', () => {
    expect(fixLine(fix(), undefined, BEFORE)).toBe('Drafting a fix.')
    expect(fixLine(fix({ ended: 'proposed' }), view(), BEFORE)).toBe('Waiting for approval. Nothing changes until an Approver approves it.')
    expect(fixLine(fix(), view({ fix_id: 'fix_01OTHER' }), BEFORE)).toBe('Drafting a fix.')
  })

  it('says it couldn’t fix this once time is up, whatever the platform last said', () => {
    expect(fixLine(fix(), view({ state: 'drafting', said: 'Drafting a fix. Nothing changes until it is deployed to live.' }), ENDS)).toBe('I couldn’t fix this.')
  })
})

describe('why a fix was handed back', () => {
  it('is the platform’s words for the reason code the hand-back carried', () => {
    expect(handedBackWords(fix({ ended: 'handed_back', why: 'no_progress' }), undefined, BEFORE, STOPPED)).toBe('A round made no progress.')
    expect(handedBackWords(fix({ ended: 'handed_back', why: 'cost_limit' }), undefined, BEFORE, STOPPED)).toBe('I reached the cost limit for one fix.')
    expect(handedBackWords(fix({ ended: 'handed_back', why: 'not_replayed' }), undefined, BEFORE, STOPPED)).toBe('The practice copies couldn’t replay the stop, so no fix could be proven.')
    expect(handedBackWords(fix({ ended: 'handed_back', why: 'widened' }), undefined, BEFORE, STOPPED)).toBe('The fix did more than a fix may do, so the platform refused it.')
  })

  it('is the reason the fix kept once the platform answers, the same as its hand-back in the run’s history (walk 11)', () => {
    const refused = 'The fix changed what a block does, so the platform refused it.'
    const back = fix({ ended: 'handed_back', why: 'widened' })
    expect(handedBackWords(back, view({ state: 'handed_back', why_handed_back: refused }), BEFORE, STOPPED)).toBe(refused)
    expect(handedBackWords(back, view({ state: 'handed_back', why_handed_back: null }), BEFORE, STOPPED)).toBe(HAND_BACK_WORDS.widened)
    expect(handedBackWords(back, view({ fix_id: 'fix_01OTHER', state: 'handed_back', why_handed_back: refused }), BEFORE, STOPPED)).toBe(HAND_BACK_WORDS.widened)
  })

  it('is the time limit when the deadline passed and nothing said why', () => {
    expect(handedBackWords(fix(), undefined, ENDS, STOPPED)).toBe(TIME_LIMIT)
    expect(TIME_LIMIT).toBe('I reached the time limit for one fix.')
  })

  it('has nothing to say while the fix is still going', () => {
    expect(handedBackWords(fix(), undefined, BEFORE, STOPPED)).toBeNull()
  })
})

const CODE_IS_ITS_OWN = 'A fix can’t change a block’s code. Change it through a sandbox copy instead.'

describe('who is offered the button', () => {
  const CAN = { can: true, why_not: null }
  const base = { operator: true, next: 'report' as const, offer: CAN, stage: null }

  it('offers it to an Operator on a stop the platform says a fix can start on', () => {
    expect(askFix(base)).toEqual({ is: 'button' })
  })

  it('tells everyone else why not, with no button', () => {
    expect(askFix({ ...base, operator: false })).toEqual({ is: 'note', words: ONLY_OPERATORS })
    expect(ONLY_OPERATORS).toBe('An Operator can ask for a fix.')
  })

  it('shows an Operator the platform’s reason when a fix can’t start, and an Approver nothing', () => {
    const offer = { can: false, why_not: 'It’s open in n8n, so it can’t be fixed now.' }
    expect(askFix({ ...base, offer })).toEqual({ is: 'note', words: offer.why_not })
    expect(askFix({ ...base, offer, operator: false })).toBeNull()
  })

  it('tells an Operator where Fix it for me isn’t turned on, in place of a dead button, and says nothing before the platform has said', () => {
    const offer = { can: false, why_not: 'Fix it for me isn’t turned on here.' }
    expect(askFix({ ...base, offer })).toEqual({ is: 'note', words: offer.why_not })
    expect(askFix({ ...base, offer, operator: false })).toBeNull()
    expect(askFix({ ...base, offer: undefined })).toBeNull()
    expect(askFix({ ...base, offer: null })).toBeNull()
  })

  it('offers it beside Retry when the platform says a fix can start, as for a block whose own code broke (walk 7)', () => {
    expect(askFix({ ...base, next: 'retry' })).toEqual({ is: 'button' })
    expect(askFix({ ...base, next: undefined })).toEqual({ is: 'button' })
    expect(askFix({ ...base, next: 'retry', operator: false })).toEqual({ is: 'note', words: ONLY_OPERATORS })
  })

  it('shows an Operator the platform’s reason beside Retry too, so no fix goes missing without a word (walk 8, S1a-15)', () => {
    const NOT_HELD = 'Fix it for me works only on a version the platform made or approved, and this run’s version wasn’t.'
    for (const why_not of ['The cause isn’t in the workflow’s own settings or wiring, so a fix can’t help.', NOT_HELD]) {
      const offer = { can: false, why_not }
      for (const next of ['retry', 'report', undefined] as const) expect(askFix({ ...base, next, offer })).toEqual({ is: 'note', words: why_not })
      expect(askFix({ ...base, next: 'retry', offer, operator: false })).toBeNull()
    }
    expect(askFix({ ...base, next: 'retry', offer: { can: false, why_not: 'Fix it for me isn’t turned on here.' } })).toEqual({ is: 'note', words: 'Fix it for me isn’t turned on here.' })
  })

  it('offers an Operator the sandbox step in its place when a fix can’t change the cause, beside Retry too (W9d)', () => {
    const offer = { can: false, why_not: CODE_IS_ITS_OWN, instead: 'change' as const }
    for (const next of ['retry', 'report', undefined] as const) expect(askFix({ ...base, next, offer })).toEqual({ is: 'change', words: CODE_IS_ITS_OWN })
    expect(askFix({ ...base, next: 'change', offer })).toEqual({ is: 'note', words: CODE_IS_ITS_OWN })
    expect(askFix({ ...base, offer, operator: false })).toBeNull()
    expect(fixLeads({ ask: { is: 'change', words: CODE_IS_ITS_OWN }, stage: null, view: undefined, approverId: null })).toBe(true)
  })

  it('offers nothing while a fix is under way or done, and again only after a no or a dropped fix', () => {
    for (const stage of ['drafting', 'ready', 'waiting', 'approved', 'testing', 'on', 'handed_back', 'test_failed'] as const) expect(askFix({ ...base, stage })).toBeNull()
    for (const stage of ['declined', 'dropped'] as const) expect(askFix({ ...base, stage })).toEqual({ is: 'button' })
  })
})

describe('the one primary button on a stop', () => {
  const view = (over = {}) => ({ can_deploy: false, asked_by: 'alice', ...over })
  it('is Fix it for me while it is offered', () => {
    expect(fixLeads({ ask: { is: 'button' }, stage: null, view: undefined, approverId: null })).toBe(true)
    expect(fixLeads({ ask: { is: 'note', words: 'x' }, stage: null, view: undefined, approverId: null })).toBe(false)
  })

  it('is Deploy to live while the platform lets this person press it, for a ready fix and one approved before', () => {
    for (const stage of ['ready', 'approved'] as const) {
      expect(fixLeads({ ask: null, stage, view: view({ can_deploy: true }), approverId: null })).toBe(true)
      expect(fixLeads({ ask: null, stage, view: view({ can_deploy: false }), approverId: null })).toBe(false)
    }
  })

  it('is Review the fix for an Approver who didn’t ask for it, while it waits for approval', () => {
    expect(fixLeads({ ask: null, stage: 'waiting', view: view(), approverId: 'bob' })).toBe(true)
    expect(fixLeads({ ask: null, stage: 'waiting', view: view(), approverId: 'alice' })).toBe(false)
  })
})

describe('the question before a fix is discarded', () => {
  it('says it can’t be got back, and that a waiting approval is withdrawn', () => {
    expect(sureDiscardFix({ state: 'ready' })).toBe('Discard this fix? You can’t get it back.')
    expect(sureDiscardFix({ state: 'waiting' })).toBe('Discard this fix? Its waiting approval is withdrawn, and you can’t get it back.')
  })
})
