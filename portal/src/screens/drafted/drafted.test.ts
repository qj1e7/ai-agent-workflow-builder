import { describe, expect, it } from 'vitest'
import deployApproval from '../../../../contracts/fixtures/builder/deploy-approval.bob.json'
import ready from '../../../../contracts/fixtures/builder/drafted.ready.json'
import listed from '../../../../contracts/fixtures/builder/drafted.list.json'
import type { AfterYesView, DraftedItemView, DraftedWorkflowView, DeployApprovalView } from '../../api/types'
import { EMPTY_DESK, desksReducer } from '../home/chatState'
import { draftedIn, EMPTY, threadReducer } from '../home/threadState'
import deployed from '../../../../contracts/fixtures/builder/drafted.deployed.json'
import deployedOff from '../../../../contracts/fixtures/builder/drafted.deployed-off.json'
import deploying from '../../../../contracts/fixtures/builder/drafted.deploying.json'
import approvalOff from '../../../../contracts/fixtures/builder/drafted.approval-off.json'
import waitingOff from '../../../../contracts/fixtures/builder/drafted.waiting-approval-off.json'
import testFailed from '../../../../contracts/fixtures/builder/drafted.test-failed.json'
import declined from '../../../../contracts/fixtures/builder/drafted.declined.json'
import waiting from '../../../../contracts/fixtures/builder/drafted.waiting.json'
import { addedWords, changingWords, declinedWords, deployLines, draftedPath, draftedPill, draftedRowWords, draftedTitle, settledWords, stepLineOf, type DeployLine } from './drafted'
import { deployMoving, stillMoving } from '../../api/draftedQueries'

describe('drafted workflow words', () => {
  it('reads Draft until it is deployed, then the approval’s own pill while it waits or was declined, as the sketch draws it', () => {
    expect(draftedPill('drafting')?.label, 'a passing moment of a draft').toBe('Draft')
    expect(draftedPill('draft')?.label).toBe('Draft')
    expect(draftedPill('waiting')).toEqual({ label: 'Waiting for approval', tone: 'wait' })
    expect(draftedPill('declined'), 'a declined draft is still a Draft (W16h A2)').toEqual(draftedPill('draft'))
    expect(draftedPill('deploying')).toEqual({ label: 'Draft', tone: 'wait' })
    expect(draftedPill('not_drafted')).toBeNull()
  })

  it('reads as the workflow it went live as: Live, until it is paused since', () => {
    expect(draftedPill('deployed')?.label).toBe('Live')
    expect(draftedPill('deployed', 'on')?.label).toBe('Live')
    expect(draftedPill('deployed', 'paused')?.label).toBe('Paused')
    expect(draftedPill('deployed', 'changed_outside'), 'turned off by the platform is Paused too').toEqual({ label: 'Paused', tone: 'bad' })
  })

  it('leaves Start from the Portal out of the step line', () => {
    const labels = stepLineOf((ready as DraftedWorkflowView).blocks).stations.map((station) => station.label)
    expect(labels[0]).toBe('Every Monday')
    expect(labels).not.toContain('Start from the Portal')
  })

  it('leaves Record the run out of the step line, since the platform adds it after every trigger', () => {
    const blocks = (ready as DraftedWorkflowView).blocks
    const record = { name: 'Record the run', kind: 'record', badge: 'ours', tag: null, next: [] } as unknown as (typeof blocks)[number]
    const labels = stepLineOf([blocks[0]!, record, ...blocks.slice(1)]).stations.map((station) => station.label)
    expect(labels).not.toContain('Record the run')
    expect(labels[0]).toBe('Every Monday')
  })

  it('draws a link only into a step something leads into, through Record the run (walk 8, major 3)', () => {
    type Block = DraftedWorkflowView['blocks'][number]
    const block = (name: string, kind: string, ...to: string[]): Block => ({ name, kind, badge: 'n8n', tag: null, next: to.map((target) => ({ exit: null, to: target })) }) as unknown as Block
    const manual = block('When clicking ‘Execute workflow’', 'manual')
    const unwired = stepLineOf([block('Start from the Portal', 'start'), manual, block('Edit Fields', 'other')])
    expect(unwired.stations.map((station) => station.label)).toEqual(['When clicking ‘Execute workflow’', 'Edit Fields'])
    expect([...unwired.unjoined]).toEqual(unwired.stations.map((station) => station.key))

    const fromStart = stepLineOf([block('Start from the Portal', 'start', 'Record the run'), manual, block('Record the run', 'record', 'Edit Fields'), block('Edit Fields', 'other')])
    // The line starts from Start from the Portal and draws its real wire to Edit Fields. The unwired trigger sits last, with no link (walk 9, m3).
    expect(fromStart.stations.map((station) => station.label)).toEqual(['Start from the Portal', 'Edit Fields', 'When clicking ‘Execute workflow’'])
    const [start, edit, trigger] = fromStart.stations
    expect(fromStart.unjoined.has(edit!.key)).toBe(false)
    expect(fromStart.unjoined.has(trigger!.key) && fromStart.unjoined.has(start!.key)).toBe(true)

    const { stations, unjoined } = stepLineOf((ready as DraftedWorkflowView).blocks)
    expect(stations.slice(1).every((station) => !unjoined.has(station.key))).toBe(true)
  })

  it('names what the check added only when it added something', () => {
    expect(addedWords(0)).toBeNull()
    expect(addedWords(1)).toBe('Added 1 thing every workflow needs.')
    expect(addedWords(3)).toBe('Added 3 things every workflow needs.')
  })

  it('says a decline in the Approver’s own words, and what an older card and the box say', () => {
    expect(declinedWords({ decided_by: 'Bob', reason: 'Not needed' })).toBe('Bob declined it: Not needed. Nothing went live.')
    expect(settledWords(1, 2)).toBe('Revision 1. Revision 2 is below.')
    expect(changingWords('Release check', 1)).toBe('Changing “Release check”, revision 1')
    expect(draftedTitle({ name: null, state: 'drafting' })).toBe('Drafting it as an n8n workflow')
  })

  it('keeps reading while the platform moves it, and stops once it settles', () => {
    expect(stillMoving({ state: 'drafting' })).toBe(true)
    expect(stillMoving({ state: 'waiting' })).toBe(true)
    expect(stillMoving({ state: 'deploying' })).toBe(true)
    expect(stillMoving({ state: 'deployed' })).toBe(false)
    expect(stillMoving({ state: 'draft' })).toBe(false)
  })

  it('keeps reading while a deploy that began is still on its way to live, whatever the card’s own state says, until it ends', () => {
    const deploy = (state: NonNullable<DeployApprovalView['deploy']>['state'], stuck = false) => ({ ...(deployApproval.deploy as NonNullable<DeployApprovalView['deploy']>), state, stuck })
    for (const state of ['pressed', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested'] as const) expect(stillMoving({ state: 'draft', deploy: deploy(state) }), state).toBe(true)
    for (const state of ['on', 'test_failed', 'failed', 'declined'] as const) expect(stillMoving({ state: 'draft', deploy: deploy(state) }), state).toBe(false)
    expect(stillMoving({ state: 'draft', deploy: deploy('moved', true) }), 'a deploy n8n didn’t take stands still').toBe(false)
  })

  it('reads an approval page again while what came after the yes still moves, and stops once it settles', () => {
    const approved = (after_yes: AfterYesView | null, deploy: DeployApprovalView['deploy'] = null) => ({ approval: { status: 'approved' as const }, deploy, after_yes })
    const at = (state: NonNullable<DeployApprovalView['deploy']>['state']) => ({ ...(deployApproval.deploy as NonNullable<DeployApprovalView['deploy']>), state })
    expect(deployMoving(approved({ state: 'approved', words: '' }))).toBe(true)
    expect(deployMoving(approved({ state: 'testing', words: '' }))).toBe(true)
    expect(deployMoving(approved({ state: 'test_failed', words: '' }))).toBe(false)
    expect(deployMoving(approved({ state: 'live', words: '' }))).toBe(false)
    for (const moving of ['pressed', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested'] as const) expect(deployMoving(approved(null, at(moving))), moving).toBe(true)
    for (const settled of ['on', 'test_failed', 'failed', 'declined'] as const) expect(deployMoving(approved(null, at(settled))), settled).toBe(false)
    expect(deployMoving(approved(null)), 'null is not deploying').toBe(false)
  })

  it('reads a waiting approval page again, so a withdrawal or another decision shows without a press (walkthrough 3, D2-07)', () => {
    const page = (status: DeployApprovalView['approval']['status']) => ({ approval: { status }, deploy: null, after_yes: null })
    expect(deployMoving(page('waiting'))).toBe(true)
    for (const ended of ['withdrawn', 'declined', 'expired', 'replaced'] as const) expect(deployMoving(page(ended)), ended).toBe(false)
  })

  it('keeps reading while the sandbox builds its copy, so Building turns to Built without a reload', () => {
    const sandbox = (state: 'building' | 'built') => ({ state, workflow_id: null, findings: [], sent_back: false })
    expect(stillMoving({ state: 'draft', sandbox: sandbox('building') })).toBe(true)
    expect(stillMoving({ state: 'draft', sandbox: sandbox('built') })).toBe(false)
  })
})

describe('a drafted workflow not set up yet, found again on Workflows', () => {
  const [unsent, sent] = listed.drafted as DraftedItemView[]
  const NOW = new Date('2026-11-17T12:00:00+08:00')

  it('says where it stands in the card’s words, with when it was saved or sent', () => {
    if (!unsent || !sent) throw new Error('the fixture lists two')
    expect(draftedRowWords(unsent, NOW)).toEqual({ name: 'Morning Hacker News digest', sub: 'Last saved Today, 9:23.' })
    expect(draftedRowWords(sent, NOW)).toEqual({ name: 'Release check', sub: 'Sent for approval Today, 9:03.' })
    expect(draftedRowWords({ ...unsent, in_n8n: true }, NOW).sub, 'its pill says Draft, so its line says it is open').toBe('Open for editing in n8n. Last saved Today, 9:23.')
    expect(draftedRowWords({ ...unsent, state: 'declined', declined_by: 'Bob', reason: 'Not needed' }, NOW).sub, 'its pill says Draft').toBe('Bob declined it: Not needed.')
    expect(draftedRowWords({ ...unsent, state: 'deploying' }, NOW).sub).toBe('It’s being deployed to live now.')
    expect(draftedRowWords({ ...unsent, name: null, state: 'drafting' }, NOW), 'its pill says Draft, so its line says it is being drafted').toEqual({ name: 'Drafting it as an n8n workflow', sub: 'It’s being drafted now.' })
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

describe('the deploy line, a function of the deploy, the switch and the card', () => {
  const lines = (fixture: unknown): DeployLine[] => deployLines(fixture as DraftedWorkflowView)
  const words = (fixture: unknown): string[] => lines(fixture).map((line) => line.words)

  it('says nothing before the first press, and the approval-off line beside Deploy to live while the switch is off', () => {
    expect(lines(ready)).toEqual([])
    expect(words(approvalOff)).toEqual(['Approval is off, so it goes live as soon as you deploy it.'])
  })

  it('says a waiting deploy waits for an Approver, and keeps the off line when a second press would go at once', () => {
    expect(words(waiting)).toEqual(['Waiting for an Approver. You can’t approve your own draft.'])
    expect(words(waitingOff)).toEqual(['Waiting for an Approver. You can’t approve your own draft.', 'Approval is off, so it goes live as soon as you deploy it.'])
  })

  it('says why the person reading can’t decide a waiting deploy, in the platform’s words (walk, 12 Dec 2026)', () => {
    const sent = 'Waiting for an Approver. You sent it, and only an Approver can decide it.'
    expect(words({ ...(waiting as object), why_not_deploy: sent }), 'Alice sent Carol’s draft and isn’t an Approver').toEqual([sent])
    expect(words({ ...(waiting as object), why_not_deploy: 'It waits for your approval.' })).toEqual(['It waits for your approval.'])
  })

  it('says a deploy on its way is being deployed, in the platform’s words', () => {
    expect(words(deploying), 'the platform’s own words, with a curly apostrophe (walk 5)').toEqual(['It’s being deployed to live now.'])
    expect(words({ ...(deploying as object), why_not_deploy: null })).toEqual(['It’s being deployed to live now.'])
  })

  it('names who approved a deploy that is on, with the way to the workflow, and says so when approval was off', () => {
    expect(lines(deployed)).toEqual([{ tone: 'ok', words: 'Approved by Bob, and deployed to live. The check passed, so it’s live.', useCaseId: 'uc_01JDRAFTRELEASE' }])
    expect(words(deployedOff)).toEqual(['Deployed to live with approval off. The check passed, so it’s live.'])
  })

  it('says why a deploy that did not go live never went live, and that a new workflow has nothing to stay as', () => {
    expect(words(testFailed)).toEqual(['The check stopped, so it never went live.'])
  })

  it('says a decline with who and why, as the card and the approval page both do', () => {
    expect(words(declined)).toEqual(['Bob declined it: Not needed. Nothing went live.'])
  })

  it('says what n8n did not take, and leaves the press to try it again', () => {
    const stuck = { ...(deploying as object), can_deploy: true, deploy: { ...(deploying.deploy as object), state: 'moved', stuck: true, words: 'n8n didn’t take it.' } }
    expect(words(stuck)).toEqual(['n8n didn’t take it.'])
  })

  it('has a line for every stage of a deploy', () => {
    const stages = ['pressed', 'waiting', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested', 'on', 'test_failed', 'failed', 'declined', 'withdrawn', 'expired'] as const
    for (const state of stages) {
      const only = deployLines({ approval: null, approval_off: false, can_deploy: false, why_not_deploy: null, deploy: { ...(deployed.deploy as object), state, words: null, stuck: false } as never })
      expect(only, state).toHaveLength(1)
      expect(only[0]?.words.length, state).toBeGreaterThan(0)
    }
  })
})
