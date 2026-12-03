import { describe, expect, it } from 'vitest'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import listed from '../../../../contracts/fixtures/builder/drafted.list.json'
import type { AfterYesView, DraftedItemView, DraftedSetUpView, DraftedWorkflowView, SetUpApprovalView } from '../../api/types'
import { EMPTY_DESK, desksReducer } from '../home/chatState'
import { draftedIn, EMPTY, threadReducer } from '../home/threadState'
import { addedWords, CHANGED_SINCE_CHECK, changingWords, checkedOnceWords, declinedWords, draftedPath, draftedPill, draftedRowWords, draftedTitle, ONE_TIME_CHECK, setUpLine, settledWords, stationsOf, TURN_ON_NOW, WAITING_FOR_CHECK } from './drafted'
import { setUpMoving, stillMoving } from '../../api/draftedQueries'

describe('drafted workflow words', () => {
  it('reads Draft until its one-time check is asked for, then the approval’s own pill while it waits or was declined, as the sketch draws it', () => {
    expect(draftedPill('drafting')?.label).toBe('Drafting')
    expect(draftedPill('draft')?.label).toBe('Draft')
    expect(draftedPill('waiting')).toEqual({ label: 'Waiting for approval', tone: 'wait' })
    expect(draftedPill('declined')).toEqual({ label: 'Declined', tone: 'quiet' })
    expect(draftedPill('approved')?.label).toBe('Draft')
    expect(draftedPill('not_drafted')).toBeNull()
  })

  it('reads as the workflow it was set up as, once that is on or paused', () => {
    expect(draftedPill('approved', false, 'draft')?.label).toBe('Draft')
    expect(draftedPill('approved', false, 'on')?.label).toBe('On')
    expect(draftedPill('approved', false, 'paused')?.label).toBe('Paused')
  })

  it('names the one-time check in the prototype’s words, and who gave it', () => {
    expect(ONE_TIME_CHECK).toBe('An Approver checks it once before it first runs.')
    expect(checkedOnceWords('Bob')).toBe('Bob checked it once.')
    expect(WAITING_FOR_CHECK).toBe('Waiting for an Approver to check it.')
    expect(TURN_ON_NOW).toBe('Press Turn on. I do a test run, which writes nothing, and turn it on if the test passes.')
  })

  it('leaves Start from the Portal out of the step line', () => {
    const labels = stationsOf((ready as DraftedWorkflowView).blocks).map((station) => station.label)
    expect(labels[0]).toBe('Every Monday')
    expect(labels).not.toContain('Start from the Portal')
  })

  it('leaves Record the run out of the step line, since the platform adds it after every trigger', () => {
    const blocks = (ready as DraftedWorkflowView).blocks
    const record = { name: 'Record the run', kind: 'record', badge: 'ours', tag: null, next: [] } as unknown as (typeof blocks)[number]
    const labels = stationsOf([blocks[0]!, record, ...blocks.slice(1)]).map((station) => station.label)
    expect(labels).not.toContain('Record the run')
    expect(labels[0]).toBe('Every Monday')
  })

  it('names what the check added only when it added something', () => {
    expect(addedWords(0)).toBeNull()
    expect(addedWords(1)).toBe('Added 1 thing every workflow needs.')
    expect(addedWords(3)).toBe('Added 3 things every workflow needs.')
  })

  it('says a decline in lower case, and what an older card and the box say', () => {
    expect(declinedWords({ decided_by: 'Bob', reason: 'Not needed' } as never)).toBe('Declined by Bob: not needed. Nothing was set up.')
    expect(settledWords(1, 2)).toBe('Revision 1. Revision 2 is below.')
    expect(changingWords('Release check', 1)).toBe('Changing “Release check”, revision 1')
    expect(draftedTitle({ name: null, state: 'drafting' })).toBe('Drafting it as an n8n workflow')
  })

  it('reads an approved draft as setting up until n8n holds it', () => {
    expect(setUpLine({ state: 'setting_up', use_case_id: null, words: null }).words).toBe('Setting it up in n8n.')
    expect(setUpLine({ state: 'set_up', use_case_id: 'uc', words: null })).toMatchObject({ kind: 'set_up', words: 'Set up as a draft.' })
  })

  it('says a version changed after the check in the platform’s own words, which name the button beside them', () => {
    expect(CHANGED_SINCE_CHECK).toBe('Changed since it was approved. Press Turn on to ask for the check again.')
    expect(setUpLine({ state: 'refused', use_case_id: null, words: null }).words).toBe(CHANGED_SINCE_CHECK)
  })

  it('keeps reading while the platform moves it, and stops once it settles', () => {
    expect(stillMoving({ state: 'drafting', set_up: null })).toBe(true)
    expect(stillMoving({ state: 'waiting', set_up: null })).toBe(true)
    expect(stillMoving({ state: 'approved', set_up: null })).toBe(true)
    expect(stillMoving({ state: 'approved', set_up: { state: 'set_up', use_case_id: 'uc', words: null } })).toBe(false)
    expect(stillMoving({ state: 'draft', set_up: null })).toBe(false)
  })

  it('reads an approval page again while what came after the yes still moves, and stops once it settles', () => {
    const approved = (after_yes: AfterYesView | null, set_up: DraftedSetUpView | null = null) => ({ approval: { status: 'approved' as const }, set_up, after_yes })
    expect(setUpMoving(approved({ state: 'approved', words: '' }))).toBe(true)
    expect(setUpMoving(approved({ state: 'testing', words: '' }))).toBe(true)
    expect(setUpMoving(approved({ state: 'test_failed', words: '' }))).toBe(false)
    expect(setUpMoving(approved({ state: 'live', words: '' }))).toBe(false)
    expect(setUpMoving(approved(null, { state: 'setting_up', use_case_id: null, words: null }))).toBe(true)
    expect(setUpMoving(approved(null)), 'null is not setting up').toBe(false)
  })

  it('reads a waiting approval page again, so a withdrawal or another decision shows without a press (walkthrough 3, D2-07)', () => {
    const page = (status: SetUpApprovalView['approval']['status']) => ({ approval: { status }, set_up: null, after_yes: null })
    expect(setUpMoving(page('waiting'))).toBe(true)
    for (const ended of ['withdrawn', 'declined', 'expired', 'replaced'] as const) expect(setUpMoving(page(ended)), ended).toBe(false)
  })

  it('keeps reading while the sandbox builds its copy, so Building turns to Built without a reload', () => {
    const sandbox = (state: 'building' | 'built') => ({ state, workflow_id: null, findings: [], sent_back: false })
    expect(stillMoving({ state: 'draft', set_up: null, sandbox: sandbox('building') })).toBe(true)
    expect(stillMoving({ state: 'draft', set_up: null, sandbox: sandbox('built') })).toBe(false)
  })
})

describe('a drafted workflow not set up yet, found again on Workflows', () => {
  const [unsent, sent] = listed.drafted as DraftedItemView[]
  const NOW = new Date('2026-11-17T12:00:00+08:00')

  it('says where it stands in the card’s words, with when it was saved or sent', () => {
    if (!unsent || !sent) throw new Error('the fixture lists two')
    expect(draftedRowWords(unsent, NOW)).toEqual({ name: 'Morning Hacker News digest', sub: 'Last saved Today, 9:23.' })
    expect(draftedRowWords(sent, NOW)).toEqual({ name: 'Release check', sub: 'Sent for approval Today, 9:03.' })
    expect(draftedRowWords({ ...unsent, in_n8n: true }, NOW).sub, 'its pill says In n8n').toBe('Last saved Today, 9:23.')
    expect(draftedRowWords({ ...unsent, state: 'declined' }, NOW).sub, 'its pill says Declined').toBe('Last saved Today, 9:23.')
    expect(draftedRowWords({ ...unsent, state: 'approved' }, NOW).sub).toBe('Setting it up in n8n.')
    expect(draftedRowWords({ ...unsent, name: null, state: 'drafting' }, NOW), 'its pill says Drafting').toEqual({ name: 'Drafting it as an n8n workflow', sub: 'Last saved Today, 9:23.' })
  })

  it('opens its card in the chat, which knows the card by the drafted workflow it shows', () => {
    expect(draftedPath('dw_01')).toBe('/?drafted=dw_01')
    const started = threadReducer(EMPTY, { type: 'arrived', reply: { answer: 'draft_started', drafted_id: 'dw_01', refused: null, parts: [], trace_id: null } })
    const revised = threadReducer(started, { type: 'draft_card', draftedId: 'dw_02', revision: 3 })
    expect(revised.messages.map(draftedIn)).toEqual(['dw_01', 'dw_02'])
    expect(draftedIn({ kind: 'me', id: 9, text: 'hello' })).toBeNull()
  })
})

describe('asking for a change', () => {
  const changing = { draftedId: 'dw_1', name: 'Release check', revision: 1 }

  it('keeps change mode until a change is taken or Cancel, and ends it with the new revision’s card', () => {
    const started = desksReducer({}, { user: 'u', action: { type: 'change_start', changing } })
    expect(started['u']?.changing).toEqual(changing)
    expect(desksReducer(started, { user: 'u', action: { type: 'change_cancel' } })['u']?.changing).toBeNull()
    const done = desksReducer(started, { user: 'u', action: { type: 'changed', text: 'post at 9 instead', draftedId: 'dw_1', revision: 2 } })['u']
    expect(done?.changing).toBeNull()
    expect(done?.text).toBe('')
    expect(done?.thread.messages.map((message) => message.kind)).toEqual(['me', 'drafted'])
  })

  it('shows their words, then the next revision’s card', () => {
    const thread = threadReducer(EMPTY, { type: 'changed', text: 'post at 9 instead', draftedId: 'dw_1', revision: 2 })
    expect(thread.messages[0]).toMatchObject({ kind: 'me', text: 'post at 9 instead' })
    expect(thread.messages[1]).toMatchObject({ kind: 'drafted', draftedId: 'dw_1', revision: 2 })
  })

  it('starts a desk with no change in progress', () => {
    expect(EMPTY_DESK.changing).toBeNull()
  })
})
