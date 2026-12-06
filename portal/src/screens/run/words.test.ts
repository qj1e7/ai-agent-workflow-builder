import { describe, expect, it } from 'vitest'
import { PRODUCT } from '../../shell/product'
import rejectedView from '@contracts/fixtures/views/rejected.final.json'
import type { ApprovalStepView, RunOutcome, RunViewOf } from '../../api/types'
import type { LiveRun } from './liveRun'
import card from '@contracts/fixtures/runs/card.json'
import failure from '@contracts/fixtures/runs/failure.json'
import rejected from '@contracts/fixtures/runs/rejected.json'
import success from '@contracts/fixtures/runs/success.json'
import { BACK_TO_WORKFLOW } from './words'
import { emptyModel, foldWire, type ChatItem, type RunModel } from './runModel'
import { stageAnswers } from './stageAnswers'
import { announcementOf, declinedBy, declinedNext, declinedNowWords, declinedOfSteps, declinedRecord, factsOf, declinedWithNext, declineTail, feedTroubleOf, lineOf, logRowsOf, messageRowsOf, runKind, runPill, scheduleShort, speakerName, stageFactsOf, stageWords, type StageFacts } from './words'

describe('the run chat', () => {
  it('names the app by its full name', () => {
    expect(speakerName({ kind: 'app' })).toBe(PRODUCT)
    expect(PRODUCT).toBe('AI Workflow Builder')
  })
})

describe('a run page whose live feed has not brought the first events', () => {
  it('waits quietly while it connects', () => {
    expect(feedTroubleOf({ is: 'connecting' }, 'dev')).toEqual({ kind: 'loading' })
  })

  it('says it is trying again while it reconnects', () => {
    expect(feedTroubleOf({ is: 'reconnecting', attempt: 3, inMs: 2000 }, 'dev')).toEqual({ kind: 'waiting', words: 'Can’t reach the platform yet. Trying again.' })
  })

  it.each([
    [404, 'not_found', 'dev', { kind: 'stop', heading: 'Run not found', lead: 'There is no run at this address.' }],
    [403, 'forbidden', 'dev', { kind: 'stop', heading: 'You can’t see this run', lead: 'This account does not have access to it.' }],
    [401, 'signed_out', 'dev', { kind: 'stop', heading: 'You’re signed out', lead: 'Sign in as one of the demo users, then open the run again.' }],
    [401, 'signed_out', 'oidc', { kind: 'stop', heading: 'You’re signed out', lead: 'Sign in again, then open the run again.' }],
    [0, 'rejected', 'dev', { kind: 'retry', heading: 'We couldn’t load this run', lead: 'Check your connection, or try again in a moment.' }],
  ] as const)('says why when the platform answers %i', (status, reason, signIn, trouble) => {
    const closed: LiveRun['connection'] = { is: 'closed', status, reason }
    expect(feedTroubleOf(closed, signIn)).toEqual(trouble)
  })
})

describe('a stop in the run\'s chat', () => {
  const stopped = (stage: 'working' | 'acting'): ChatItem => ({ kind: 'stopped', seq: 1, at: 0 as ChatItem['at'], stage })
  it('is plain before anything is written and red while writing', () => {
    expect(lineOf(stopped('working'), (id) => id, null).tone).toBe('plain')
    expect(lineOf(stopped('acting'), (id) => id, null).tone).toBe('bad')
  })
})

describe('a Tell in the run\'s chat', () => {
  const nameOf = (id: string) => id
  const told = (line: string, bad: boolean): ChatItem => ({ kind: 'told', seq: 1, at: 0 as ChatItem['at'], line, bad, block: 'Tell the team', status: bad ? 'not_confirmed' : 'sent' })

  it('is the platform saying what it sent, or why nothing was, in its own words', () => {
    const would = 'Would have posted to CODESparks Ops and emailed the team’s list. Nothing was sent in a test run.'
    expect(lineOf(told(would, false), nameOf, null)).toEqual({ speaker: { kind: 'platform' }, text: would, tone: 'plain' })
    expect(lineOf(told('Not confirmed: Teams answered 502. It is not sent again.', true), nameOf, null).tone).toBe('bad')
  })
})

describe('the end of a run that wrote nothing, in the run\'s chat', () => {
  const finished = (outcome: RunOutcome, blocks: readonly string[] | null = null): ChatItem => ({ kind: 'finished', seq: 2, at: 0 as ChatItem['at'], outcome, count: 0, operation: null, blocks })

  it('says nothing was written, which a Tell line before it never contradicts', () => {
    expect(lineOf(finished('nothing_to_write'), (id) => id, null).text).toBe('Done. Changed nothing.')
    expect(lineOf(finished('test_passed'), (id) => id, null).text).toBe('Done. Changed nothing.')
  })

  it('names n8n’s own blocks that ran and may have changed data, and never says nothing was written (walk 7, W9a open point 5)', () => {
    const line = (blocks: readonly string[] | null) => lineOf(finished('may_have_changed', blocks), (id) => id, null)
    expect(line(['HTTP Request', 'Code in JavaScript'])).toEqual({
      speaker: { kind: 'app' },
      text: 'Done. “HTTP Request” and “Code in JavaScript” ran, and they may have changed data in another system.',
      tone: 'ok',
    })
    expect(line(['Create an issue']).text).toBe('Done. “Create an issue” ran, and it may have changed data in another system.')
    expect(line(null).text, 'n8n’s record can’t say what ran').toBe('Done. The platform can’t tell which steps ran, so it may have changed data in another system.')
  })
})

describe('the declined record', () => {
  const nameOf = (id: string) => ({ alice: 'Alice', bob: 'Bob' })[id] ?? id
  const step = (index: number, change: Partial<ApprovalStepView>): ApprovalStepView => ({ index, label: `Step ${index}`, status: 'open', decided_by: null, decided_at: null, reason: null, post: 'sent', ...change })

  it('says who declined, that nothing was written, and why when there is a reason', () => {
    expect(declinedRecord({ by: 'bob', approvedBy: [], reason: 'Wrong version' }, nameOf)).toBe('Declined by Bob. Nothing was written. Reason: Wrong version.')
    expect(declinedRecord({ by: 'bob', approvedBy: [], reason: null }, nameOf)).toBe('Declined by Bob. Nothing was written.')
  })

  it('tells the person who declined, right after, that nothing was written and why, as the prototype’s message does', () => {
    expect(declinedNowWords({ reason: 'Wrong version' })).toBe('Declined. Nothing was written. Reason: Wrong version.')
    expect(declinedNowWords({ reason: null })).toBe('Declined. Nothing was written.')
  })

  it('keeps a first yes, so the record says both', () => {
    expect(declinedRecord({ by: 'alice', approvedBy: ['bob'], reason: 'Not this week' }, nameOf)).toBe('Approved by Bob, then declined by Alice. Nothing was written. Reason: Not this week.')
  })

  it('ends the reason with one full stop, whatever the Approver typed', () => {
    expect(declineTail({ reason: 'Is it tested?' })).toBe('Nothing was written. Reason: Is it tested?')
    expect(declineTail({ reason: 'Wrong version.' })).toBe('Nothing was written. Reason: Wrong version.')
  })

  it('has a short form for a line with room for only who declined', () => {
    expect(declinedBy({ by: 'bob' }, nameOf)).toBe('Declined by Bob')
  })

  it('reads its facts from a request’s steps, the same as the run route gives them', () => {
    const view = rejectedView as RunViewOf<'rejected'>
    expect(declinedOfSteps(view.approval.steps)).toEqual({ by: 'bob', approvedBy: [], reason: 'Wrong version' })
    const second = [step(0, { status: 'approved', decided_by: 'bob' }), step(1, { status: 'declined', decided_by: 'alice', reason: 'Needs testing first' })]
    expect(declinedOfSteps(second)).toEqual({ by: 'alice', approvedBy: ['bob'], reason: 'Needs testing first' })
    expect(declinedOfSteps([step(0, { status: 'approved', decided_by: 'bob' })])).toBeNull()
  })

  it('is the last word of a declined run’s chat, which never says Done', () => {
    const declined: ChatItem = { kind: 'declined', seq: 1, at: 0 as ChatItem['at'], record: { by: 'bob', approvedBy: [], reason: 'Wrong version' } }
    expect(lineOf(declined, nameOf, null).text).toBe('Declined by Bob. Nothing was written. Reason: Wrong version. The run ended.')
    expect(lineOf(declined, nameOf, 'Change what it does, or run the test again.').text).toBe('Declined by Bob. Nothing was written. Reason: Wrong version. The run ended. Change what it does, or run the test again.')
  })

  it('says what happens next only when the platform will do it: a test waits for its owner, a schedule runs again', () => {
    const now = new Date('2026-11-12T12:00:00+08:00')
    const monday = { at: '2026-11-16T01:00:00Z', zone: 'Asia/Singapore' }
    expect(declinedNext({ test: true, watchlist: false }, monday, now)).toBe('Change what it does, or run the test again.')
    expect(declinedNext({ test: false, watchlist: true }, monday, now)).toBe('The tickets will be proposed again at the next check, Mon 16 Nov, 9:00.')
    expect(declinedNext({ test: false, watchlist: false }, monday, now)).toBe('It runs again Mon 16 Nov, 9:00.')
    expect(declinedNext({ test: false, watchlist: true }, null, now), 'nothing is due, so nothing is promised').toBeNull()
  })

  it('puts what happens next after the record, in one sentence each', () => {
    const declined = { by: 'bob', approvedBy: [], reason: 'Wrong version' }
    expect(declinedWithNext(declined, 'Change what it does, or run the test again.', nameOf)).toBe('Declined by Bob. Nothing was written. Reason: Wrong version. Change what it does, or run the test again.')
    expect(declinedWithNext(declined, null, nameOf)).toBe('Declined by Bob. Nothing was written. Reason: Wrong version.')
  })
})

const NAMES: Record<string, string> = { alice: 'Alice', bob: 'Bob', carol: 'Carol' }
const named = (id: string) => NAMES[id] ?? id
const QUICK = ['Not this week', 'Wrong version', 'Needs testing first']
const replay = (raw: readonly { run_id: string; seq: number }[], upTo = Infinity): RunModel => {
  const kept = raw.filter((item) => item.seq <= upTo)
  return foldWire(emptyModel, kept, kept[0]?.run_id ?? '')
}

type Wire = { run_id: string; seq: number; kind?: string; data?: Record<string, unknown> }

/** The same run, updating a Confluence page in place of creating a Jira ticket. */
const pageUpdate = (raw: readonly Wire[]): Wire[] =>
  raw.map((item) => {
    if (item.kind === 'write_action_proposed') return { ...item, data: { ...item.data, actions: [{ connector: 'confluence', operation: 'update_page', line: 'Update the page' }] } }
    if (item.kind === 'write_action_done') return { ...item, data: { ...item.data, connector: 'confluence', operation: 'update_page', external_reference: 'PAGE-7' } }
    return item
  })

/** The same run with two Approvers, one after the other: Carol says yes first, then Bob. */
const twoYeses = (raw: readonly Wire[]): Wire[] =>
  raw
    .flatMap((item): Wire[] => {
      if (item.kind === 'approval_requested') {
        const open = (index: number, label: string) => ({ index, label, status: 'open', decided_by: null, decided_at: null, reason: null })
        return [{ ...item, data: { ...item.data, steps: [open(0, 'First approver'), open(1, 'Second approver')] } }]
      }
      if (item.kind === 'approval_decided') return [{ ...item, data: { ...item.data, by: 'carol' } }, { ...item, data: { ...item.data, step: 1 } }]
      return [item]
    })
    .map((item, index) => ({ ...item, seq: index + 1 }))

describe('a run followed from its own events, in the same stage words', () => {
  const words = (model: RunModel) => stageWords(stageFactsOf(model), named)

  it('reads where a run stands from its events, and calls a run retried after a stop Retrying', () => {
    expect(words(replay(failure)), 'the events carry no troubleshooter sentence, so a stop reads Stopped').toBe('Stopped')
    expect(words(replay(success, 6))).toBe('Running')
    expect(words(replay(success, 15))).toBe('Waiting for approval')
    expect(words(replay(success, 18))).toBe('Creating the ticket')
    expect(words(replay(success))).toBe('MOCK-142 created, approved by Bob')
    expect(words(replay(rejected))).toBe('Declined by Bob. Nothing was written.')
    const retried = { ...replay(failure), phase: { state: 'pending' }, chat: [...replay(failure).chat, { kind: 'retried', by: 'alice', seq: 15, at: 0 as ChatItem['at'] }] } as RunModel
    expect(words(retried)).toBe('Retrying')
    expect(runPill(stageFactsOf(retried)), 'a retry runs, as any run at work does').toEqual({ label: 'Running', tone: 'new' })
  })

  it('says what a run writes from what it does, before and after the write lands', () => {
    expect(words(replay(pageUpdate(success), 18))).toBe('Writing the changes')
    expect(words(replay(pageUpdate(success)))).toBe('PAGE-7 written, approved by Bob')
  })

  it('gives the troubleshooter’s Now row in the same words, naming every Approver who said yes', () => {
    const now = (model: RunModel) => stageAnswers(model, '', named).find((answer) => answer.label === 'Now')?.text
    expect(now(replay(success, 6))).toBe('Running…')
    expect(now(replay(success, 15))).toBe('Waiting for approval.')
    expect(now(replay(success, 18))).toBe('Bob approved. Creating the ticket…')
    expect(now(replay(pageUpdate(success), 18))).toBe('Bob approved. Writing the changes…')
    expect(now(replay(twoYeses(success), 19))).toBe('Carol and Bob approved. Creating the ticket…')
    expect(stageAnswers(replay(success), 'Found 1.2.16.', named)).toEqual([])
  })

  it('says which step of two each Approver approved, never a step’s inner label (walk 4, minor 16)', () => {
    const decided = replay(twoYeses(success)).chat.filter((item) => item.kind === 'decided')
    expect(decided.map((item) => lineOf(item, named, null).text)).toEqual(['Carol approved step 1 of 2.', 'Bob approved step 2 of 2.'])
  })

  it('never says a declined run wrote anything', () => {
    const facts = stageFactsOf(replay(rejected))
    expect(facts.refs).toEqual([])
    expect(stageWords(facts, named)).not.toMatch(/created|written$/)
  })
})

describe('the first line over a run', () => {
  it('names today’s run by its time, and another day by its day', () => {
    const now = new Date('2026-11-13T05:00:00Z')
    expect(runKind('2026-11-13T00:00:00Z', now)).toBe('Today’s run, 8:00')
    expect(runKind('2026-11-12T00:00:00Z', now)).toBe('Yesterday’s run, 8:00')
    expect(runKind('2026-11-03T00:00:00Z', now)).toBe('Run on Tue 3 Nov, 8:00')
  })
})

describe('What happened, in plain steps', () => {
  const rows = (model: RunModel) => logRowsOf(model.chat, named, QUICK).map((row) => `${row.time} ${row.agent ? `${row.agent.display}: ` : ''}${row.text}`)

  it('tells an approved run in plain steps, each with its time to the second, built from the events and not from the agents’ words', () => {
    expect(rows(replay(success))).toEqual([
      '10:14:04 Checked GitHub: found 1.2.16',
      '10:14:05 Drafted 1 Jira ticket',
      '10:14:08 Asked an Approver, with a notice in Teams',
      '10:20:23 Bob approved',
      '10:20:26 Created MOCK-142',
    ])
  })

  it('has no row for who started the run, who joined, that it finished, or what the agents said or reported', () => {
    for (const model of [replay(success), replay(rejected), replay(card)]) {
      const told = rows(model).join(' ')
      expect(told).not.toMatch(/started the run|joined|Done\.|Planner|Version checker|Please |I suggest|LangGraph has a new release/)
    }
  })

  it('never says yes as a noun', () => {
    for (const model of [replay(success), replay(rejected)]) expect(rows(model).join(' ')).not.toMatch(/\bsaid yes\b|\ba yes\b|\byour yes\b/i)
  })

  it('ends a declined run on the one row that says who declined and that nothing was written', () => {
    const told = rows(replay(rejected))
    expect(told.at(-1)).toBe('10:18:11 Bob declined: wrong version. Nothing was written.')
    expect(told.filter((row) => /declined/.test(row))).toHaveLength(1)
    expect(told.join(' ')).not.toMatch(/created|Created/)
  })

  it('says a stopped run stopped, and leaves what was written to the troubleshooter’s Affected line', () => {
    expect(rows(replay(failure)).at(-1)).toMatch(/The run stopped\.$/)
  })

  it('reads a card run’s releases and its drafted ticket the same way', () => {
    expect(rows(replay(card))).toContain('10:14:04 Checked GitHub: found 1.2.16')
    expect(rows(replay(card))).toContain('10:14:09 Drafted 1 Jira ticket')
  })
})

describe('the agents’ own words, for support', () => {
  const messages = (model: RunModel) => messageRowsOf(model.chat).map((row) => `${row.time} ${row.agent ? `${row.agent.display}: ` : ''}${row.text}`)

  it('gives what each agent said, with its name, in order, and nothing the plain steps already say', () => {
    expect(messages(replay(success))).toEqual([
      '10:14:02 Planner: Please check LangGraph for new releases.',
      '10:14:05 Version checker: LangGraph has a new release: 1.2.16. I suggest one ticket.',
      "10:14:05 Planner: Agreed. I’ll draft one ticket for an Approver to check.",
    ])
  })

  it('never repeats the agents’ report as an unlabelled line', () => {
    for (const model of [replay(success), replay(rejected)]) {
      for (const row of messageRowsOf(model.chat)) expect(row.agent, row.text).not.toBeNull()
    }
  })

  it('has nothing when no agent spoke', () => {
    expect(messages(replay(success, 1))).toEqual([])
  })
})

describe('the stage words, one function for the row, the banner, the strip and Recent runs', () => {
  const base: StageFacts = { state: 'succeeded', count: 0, tickets: true, approvedBy: [], declinedBy: null, whyStopped: null }
  const nameOf = (id: string) => ({ bob: 'Bob', alice: 'Alice' })[id] ?? id
  const stage = (change: Partial<StageFacts>) => stageWords({ ...base, ...change }, nameOf)

  it('says why a run stopped in the troubleshooter’s sentence from the platform, as a phrase', () => {
    expect(stage({ state: 'failed', whyStopped: 'An agent could not finish its work.' })).toBe('An agent could not finish its work')
    expect(stage({ state: 'failed', whyStopped: "The workflow has no Start from the Portal block, so the Portal couldn’t start it." })).toBe(
      "The workflow has no Start from the Portal block, so the Portal couldn’t start it",
    )
  })

  it('says a stopped test run is a test run, in the words and the pill', () => {
    expect(stage({ state: 'failed', test: true, whyStopped: 'A step in the workflow engine failed.' })).toBe('Test run stopped: a step in the workflow engine failed')
    expect(stage({ state: 'failed', test: true, whyStopped: 'GitHub didn’t answer.' })).toBe('Test run stopped: GitHub didn’t answer')
    expect(stage({ state: 'failed', test: true, whyStopped: 'GitHub didn’t answer.' })).toBe('Test run stopped: GitHub didn’t answer')
    expect(stage({ state: 'failed', test: true })).toBe('Test run stopped')
    expect(runPill(factsOf('failed', { test: true })).label).toBe('Test run stopped')
    expect(runPill(factsOf('failed')).label).toBe('Stopped')
  })

  it('says only Stopped when the platform has not said why, and never guesses from the reason code', () => {
    expect(stage({ state: 'failed' })).toBe('Stopped')
  })

  it('says a run that waits needs a yes, and a run in progress is running', () => {
    expect(stage({ state: 'awaiting_approval', count: 1 })).toBe('Waiting for approval')
    for (const state of ['pending', 'working', 'proposed'] as const) expect(stage({ state })).toBe('Running')
  })

  it('says what a run that is writing creates', () => {
    expect(stage({ state: 'acting', count: 1 })).toBe('Creating the ticket')
    expect(stage({ state: 'acting', count: 2 })).toBe('Creating the tickets')
    expect(stage({ state: 'acting', count: 2, tickets: false })).toBe('Writing the changes')
  })

  it('names no ticket, and no write, for a run that is past its yes with nothing proposed to write', () => {
    expect(stage({ state: 'acting', count: 0, writes: false })).toBe('Running')
    expect(stage({ state: 'acting', count: 0, tickets: false, writes: false })).toBe('Running')
  })

  it('says what a finished run wrote and who said yes, and only that there was nothing to write when it wrote nothing', () => {
    expect(stage({ count: 1, approvedBy: ['bob'] })).toBe('1 ticket created, approved by Bob')
    expect(stage({ count: 2, approvedBy: ['bob', 'alice'] })).toBe('2 tickets created, approved by Bob and Alice')
    expect(stage({ count: 1, tickets: false })).toBe('1 change written')
    expect(stage({ count: 0 }), 'a run that wrote nothing may still have found something (walk 7, S3-09)').toBe('Changed nothing')
  })

  it('says a run whose own n8n blocks ran may have changed data, never that there was nothing to write', () => {
    expect(stage({ count: 0, outcome: 'may_have_changed' })).toBe('May have changed data in another system')
  })

  it('says a declined run wrote nothing, and never says created', () => {
    expect(stage({ state: 'rejected', declinedBy: 'bob' })).toBe('Declined by Bob. Nothing was written.')
    expect(stage({ state: 'rejected' })).toBe('Declined. Nothing was written.')
  })

  it('says a test run passed and wrote nothing, never that it is done or found nothing new', () => {
    expect(stage({ outcome: 'test_passed' }), 'a test run of a workflow with no Ask an Approver step reaches none (walk 4, major 1)').toBe('Test run passed. Changed nothing.')
    expect(stage({ outcome: 'nothing_to_write', test: true })).toBe('Test run passed. Changed nothing.')
    expect(runPill({ ...base, outcome: 'test_passed' })).toEqual({ label: 'Test run passed', tone: 'ok' })
    expect(runPill({ ...base, outcome: 'nothing_to_write', test: true })).toEqual({ label: 'Test run passed', tone: 'ok' })
  })

  it('reads a test run’s outcome from its own events', () => {
    const end = { run_id: 'run_01JB8', seq: 9, ts: '2026-11-03T02:14:06Z', actor: { kind: 'platform', id: 'platform', display: 'Platform' }, summary: '', kind: 'run_succeeded', data: { outcome: 'test_passed' } }
    const passed = foldWire(emptyModel, [...success.slice(0, 8), end], 'run_01JB8')
    expect(stageWords(stageFactsOf(passed), (id) => id)).toBe('Test run passed. Changed nothing.')
  })

  it('has one pill for each run state, in the sketch’s words', () => {
    expect(runPill({ ...base, state: 'failed' })).toEqual({ label: 'Stopped', tone: 'bad' })
    expect(runPill({ ...base, state: 'working' })).toEqual({ label: 'Running', tone: 'new' })
    expect(runPill({ ...base, state: 'awaiting_approval' })).toEqual({ label: 'Waiting for approval', tone: 'wait' })
    expect(runPill({ ...base, count: 1 })).toEqual({ label: 'Done', tone: 'ok' })
    expect(runPill(base), 'a run that ran to the end and wrote nothing is done too (walk 7, S3-09)').toEqual({ label: 'Done', tone: 'ok' })
    expect(runPill({ ...base, state: 'rejected' })).toEqual({ label: 'Declined', tone: 'quiet' })
  })
})

describe('a schedule in few words', () => {
  it('reads Daily 8:00, Weekdays 9:30 or Mon 13:00', () => {
    expect(scheduleShort({ day: 'every_day', at: '08:00' })).toBe('Daily 8:00')
    expect(scheduleShort({ day: 'weekdays', at: '09:30' })).toBe('Weekdays 9:30')
    expect(scheduleShort({ day: 'monday', at: '13:00' })).toBe('Mon 13:00')
  })
})

describe('a read in the plain steps', () => {
  const at = Date.parse('2026-11-25T02:00:00Z') as ChatItem['at']
  const read = (seq: number, over: Partial<Extract<ChatItem, { kind: 'checked' }>>): ChatItem => ({ kind: 'checked', seq, at, newest: null, problem: null, reason: null, source: 'GitHub', software: null, state: null, ...over })
  const texts = (items: ChatItem[]) => logRowsOf(items, named, QUICK).map((row) => row.text)

  it('says a read that failed was not read, and why, and never that no release was found', () => {
    expect(texts([read(1, { software: 'fastapi/fastapi', problem: 'GitHub couldn’t find that repository, or its key can’t see it.' })])).toEqual(['Couldn’t read fastapi/fastapi on GitHub: GitHub couldn’t find that repository, or its key can’t see it.'])
  })

  it('says a read that worked but could not be checked was not checked, with its reason, never not read', () => {
    expect(texts([read(1, { software: 'FastAPI', reason: 'Our version x is not a version number.' })])).toEqual(['Couldn’t check FastAPI: Our version x is not a version number.'])
  })

  it('names the right source: npm, Maven Central or GitHub', () => {
    expect(texts([read(1, { source: 'npm', software: 'Express', newest: '5.1.0' })])).toEqual(['Checked npm: found 5.1.0'])
    expect(texts([read(1, { source: 'Maven Central', software: 'Guava', problem: 'Maven Central had a problem.' })])).toEqual(['Couldn’t read Guava on Maven Central: Maven Central had a problem.'])
  })

  it('names each software when the run read more than one, and says nothing of the name when it read one', () => {
    const two = texts([read(1, { software: 'fastapi/fastapi', newest: '0.165.0' }), read(2, { software: 'langchain-ai/langgraph', newest: '1.2.16' })])
    expect(two).toEqual(['Checked fastapi/fastapi on GitHub: found 0.165.0', 'Checked langchain-ai/langgraph on GitHub: found 1.2.16'])
    expect(texts([read(1, { software: 'fastapi/fastapi', newest: '0.165.0' })])).toEqual(['Checked GitHub: found 0.165.0'])
  })

  it('says a read that found no stable release as that', () => {
    expect(texts([read(1, { software: 'fastapi/fastapi' })])).toEqual(['Checked GitHub: no stable releases found'])
  })

  it('never says a release that isn’t newer than our version as if it were found new (walk 10, minor 10)', () => {
    expect(texts([read(1, { software: 'LangGraph', newest: '1.2.25', state: 'up_to_date' })])).toEqual(['Checked GitHub: newest is 1.2.25, not newer than ours'])
    expect(texts([read(1, { software: 'LangGraph', newest: '1.2.25', state: 'starting_point' })])).toEqual(['First check: newest on GitHub is 1.2.25. Later checks look for newer ones.'])
    expect(texts([read(1, { software: 'LangGraph', newest: '1.2.26', state: 'behind' })])).toEqual(['Checked GitHub: found 1.2.26'])
  })
})

describe('what the live region speaks', () => {
  const asOf = (model: RunModel, kind: ChatItem['kind']) => model.chat.findLast((item) => item.kind === kind)

  it('never speaks an agent’s words as the app’s own, or as anyone’s', () => {
    const said = asOf(replay(success), 'said')
    if (!said) throw new Error('the fixture has agent messages')
    expect(announcementOf(said, named, null)).toBeNull()
  })

  it('speaks what the platform did, with who says it', () => {
    const asked = asOf(replay(success), 'asked')
    if (!asked) throw new Error('the fixture asks')
    expect(announcementOf(asked, named, null)).toBe('Approval gate: Asked for approval in Teams, in CODESparks Ops. An Approver decides in the Portal, and nothing is written until then.')
  })

  it('has nothing to say before anything arrives', () => {
    expect(announcementOf(undefined, named, null)).toBeNull()
  })
})


describe('the run page’s back link (W16h B12)', () => {
  it('does not repeat the workflow name that the title already shows', () => {
    expect(BACK_TO_WORKFLOW).toBe('Back to the workflow')
  })
})
