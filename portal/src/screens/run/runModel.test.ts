import useCase from '@contracts/fixtures/builder/use-case.json'
import cardUseCase from '@contracts/fixtures/builder/use-case.versioned.json'
import card from '@contracts/fixtures/runs/card.json'
import expired from '@contracts/fixtures/runs/expired.json'
import failure from '@contracts/fixtures/runs/failure.json'
import liveCheck from '@contracts/fixtures/runs/live-check.json'
import lost from '@contracts/fixtures/runs/lost.json'
import rejected from '@contracts/fixtures/runs/rejected.json'
import success from '@contracts/fixtures/runs/success.json'
import { describe, expect, it } from 'vitest'
import type { BlockKind } from '../../api/types'
import { runId } from '../../stream/brand'
import { parseEvent, type RunEvent } from '../../stream/parse'
import { emptyModel, fold, foldAll, isFinished, LIVE_CHECK_STEP, stationsOf, type PlanBlock, type RunModel, type Station } from './runModel'
import { lineOf } from './words'

interface Raw {
  readonly run_id: string
  readonly seq: number
}

function parsed(raw: readonly Raw[]): RunEvent[] {
  return raw.map((item) => {
    const result = parseEvent(item, runId(item.run_id))
    if (!result.ok) throw new Error(result.problem)
    return result.event
  })
}

const replay = (raw: readonly Raw[], upTo = Infinity): RunModel => foldAll(emptyModel, parsed(raw.filter((item) => item.seq <= upTo)))

const planOf = (blocks: readonly { key: string; name: string; kind: string }[]): PlanBlock[] => blocks.map((block) => ({ key: block.key, name: block.name, kind: block.kind as BlockKind }))
const PLAN = planOf(useCase.plan)
const STARTED = 'Started by Alice'
const line = (model: RunModel, plan: readonly PlanBlock[] | null = PLAN) => stationsOf(model, plan, STARTED)

const shape = (stations: readonly Station[]) => stations.map((s) => `${s.key}:${s.state}:${s.face}`)
const at = (iso: string) => Date.parse(iso)
/** When the step's timer counts from: only the step at work has one. */
const since = (station: Station | undefined) => (station?.under?.kind === 'timer' ? station.under.since : null)

function event(seq: number, kind: string, data: Record<string, unknown>, actor = { kind: 'platform', id: 'platform', display: 'Platform' }, ts = '2026-11-04T02:20:00Z', summary = ''): RunEvent {
  const result = parseEvent({ run_id: 'run_01JB9', seq, ts, actor, summary, kind, data }, runId('run_01JB9'))
  if (!result.ok) throw new Error(result.problem)
  return result.event
}

describe('a run that was approved and wrote its ticket', () => {
  const model = replay(success)

  it('ends succeeded, with what it wrote and who approved it', () => {
    expect(model.seq).toBe(success.length)
    expect(model.phase).toEqual({ state: 'succeeded', outcome: 'written' })
    expect(model.written.map((w) => [w.connector, w.operation])).toEqual([['jira', 'create_ticket']])
    expect(model.written.map((w) => w.ref)).toEqual(['MOCK-142'])
    expect(model.written.map((w) => w.url)).toEqual(['/jira/MOCK-142'])
    expect(model.approvedBy).toEqual(['bob'])
    expect(model.startedBy).toBe('alice')
    expect(model.people).toMatchObject({ alice: 'Alice', bob: 'Bob' })
    expect(model.approvalId).toBe('apr_01JB8')
  })

  it('draws only the workflow’s blocks, every one done, with the agent that did the work happy', () => {
    expect(shape(line(model))).toEqual(['trigger:done:idle', 'agent:0:done:success', 'gate:done:idle', 'write:done:idle'])
  })

  it('puts the ticket it wrote under the write, and nothing under any other step', () => {
    expect(line(model).map((s) => s.under)).toEqual([null, null, null, { kind: 'tickets', written: [{ connector: 'jira', operation: 'create_ticket', ref: 'MOCK-142', url: '/jira/MOCK-142' }] }])
  })

  it('names the steps from the plan, the gate as asking for a yes, and puts the agent above its step', () => {
    const stations = line(model)
    expect(stations.map((s) => s.label)).toEqual(['Started by Alice', 'Read every source', 'Ask an Approver', 'Create Jira tickets'])
    expect(stations.map((s) => s.icon)).toEqual(['person', 'read', 'gate', 'write'])
    expect(stations.map((s) => s.agent)).toEqual([null, { id: 'version_checker', display: 'Version checker' }, null, null])
  })

  it('says the version checker’s step in the sketch’s words, and the write in the plan’s', () => {
    const cardRun = replay(card)
    expect(line(cardRun, planOf(cardUseCase.plan)).map((s) => s.label)).toEqual(['Started by Alice', 'Check release', 'Ask an Approver', 'Create Jira tickets'])
  })

  it('draws the same line without a plan, naming steps after their agents', () => {
    expect(line(model, null).map((s) => s.label)).toEqual(['Started by Alice', 'Version checker', 'Ask an Approver', 'Write in Jira'])
  })

  it('starts with the schedule’s clock when the schedule started the run', () => {
    const scheduled = foldAll(emptyModel, [event(1, 'run_created', { use_case_id: 'uc_1', use_case_version: 1, started_by: 'alice', trigger: 'schedule' })])
    const first = stationsOf(scheduled, PLAN, 'Daily 8:00')[0]
    expect(first).toMatchObject({ label: 'Daily 8:00', icon: 'schedule', state: 'done' })
  })

  it('tells the run as a chat, with no workflow plumbing in it', () => {
    expect(model.chat.map((item) => item.kind)).toEqual(['started', 'joined', 'said', 'checked', 'said', 'said', 'drafted', 'asked', 'decided', 'written', 'finished'])
    const asked = model.chat.find((item) => item.kind === 'asked')
    expect(asked).toMatchObject({ channel: 'CODESparks Ops', posted: true })
    expect(model.chat.find((item) => item.kind === 'decided')).toMatchObject({ by: 'bob', verdict: 'approve', step: null })
    expect(model.chat.find((item) => item.kind === 'finished')).toMatchObject({ outcome: 'written', count: 1, operation: 'create_ticket' })
    for (const item of model.chat) if (item.kind === 'said') expect(item.text).not.toMatch(/n8n|execution/i)
  })
})

describe('the same run part way', () => {
  it('while the Version checker reads, has the checker’s step at work and the rest not reached', () => {
    const model = replay(success, 6)
    expect(model.phase.state).toBe('working')
    expect(shape(line(model))).toEqual(['trigger:done:idle', 'agent:0:now:working', 'gate:todo:idle', 'write:todo:idle'])
  })

  it('while the Planner picks the agents, has the first step at work with the Planner above it', () => {
    const model = replay(success, 3)
    const stations = line(model)
    expect(stations).toHaveLength(4)
    expect(shape(stations)).toEqual(['trigger:done:idle', 'agent:0:now:thinking', 'gate:todo:idle', 'write:todo:idle'])
    expect(stations[1]?.agent).toEqual({ id: 'planner', display: 'Planner' })
  })

  it('without a plan, keeps one agent step for the Planner’s pick, so the gate is never the step at work', () => {
    const model = replay(success, 1)
    expect(shape(line(model, null))).toEqual(['trigger:done:idle', 'agent:0:now:thinking', 'gate:todo:idle', 'write:todo:idle'])
  })

  it('times the first step from the start of the run, through the Planner’s pick, and no other step', () => {
    const started = at(success[0]?.ts ?? '')
    for (const upTo of [1, 3, 4, 6]) expect(line(replay(success, upTo)).map(since)).toEqual([null, started, null, null])
  })

  it('at the gate, waits for a yes with the agent’s step done', () => {
    const model = replay(success, 15)
    expect(model.phase.state).toBe('awaiting_approval')
    expect(shape(line(model))).toEqual(['trigger:done:idle', 'agent:0:done:success', 'gate:wait:idle', 'write:todo:idle'])
    expect(line(model).map(since)).toEqual([null, null, null, null])
  })

  it('says nothing under the waiting gate until the platform says the request is in Teams, then who it went to', () => {
    expect(line(replay(success, 14))[2]?.under).toBeNull()
    expect(line(replay(success, 15))[2]?.under).toEqual({ kind: 'sent', to: ['Bob'] })
    expect(line(replay(success, 16))[2]?.under, 'nothing once Bob has decided').toBeNull()
  })

  it('says the request could not be sent when the post to Teams failed', () => {
    const failed = fold(replay(success, 14), event(15, 'approval_announce_failed', { approval_id: 'apr_01JB8', channel: 'CODESparks Ops', message: 'Teams is down' }))
    expect(line(failed)[2]?.under).toEqual({ kind: 'unsent' })
  })

  it('after the yes, writes while the gate shows done, timing the write from the yes', () => {
    const model = replay(success, 16)
    expect(model.phase.state).toBe('acting')
    const stations = line(model)
    expect(shape(stations).slice(2)).toEqual(['gate:done:idle', 'write:now:idle'])
    expect(since(stations[3])).toBe(at(success[15]?.ts ?? ''))
  })
})

describe('a request with two steps', () => {
  const steps = [
    { index: 0, label: 'Team approver', status: 'open', decided_by: null, decided_at: null, reason: null, sent_to: [], sent_at: null },
    { index: 1, label: 'Second approver', status: 'waiting', decided_by: null, decided_at: null, reason: null, sent_to: [], sent_at: null },
  ]
  const person = (id: string, display: string) => ({ id, display })
  const everyone = [person('bob', 'Bob'), person('carol', 'Carol'), person('dave', 'Dave')]
  const sentTo = [everyone, everyone]
  const asked = foldAll(replay(success, 12), [
    event(13, 'approval_requested', { approval_id: 'apr_2', steps, link: '/approvals/apr_2' }),
    event(14, 'approval_announced', { approval_id: 'apr_2', channel: 'CODESparks Ops', link: '/approvals/apr_2', sent_to: sentTo, sent_at: '2026-11-04T02:20:00Z' }),
  ])

  it('names each step’s own Approvers in turn, and never again whoever said yes to the first', () => {
    expect(line(asked)[2]?.under).toEqual({ kind: 'sent', to: ['Bob', 'Carol', 'Dave'] })
    const bob = { kind: 'user', id: 'bob', display: 'Bob' }
    const second = fold(asked, event(15, 'approval_decided', { approval_id: 'apr_2', step: 0, verdict: 'approve', by: 'bob' }, bob))
    expect(second.phase.state).toBe('awaiting_approval')
    expect(line(second)[2]?.under).toEqual({ kind: 'sent', to: ['Carol', 'Dave'] })
  })

  it('says who was reminded, that the Admins were told, or that Teams never took it, and changes nothing else about the request', () => {
    const sent = event(15, 'approval_reminded', { approval_id: 'apr_2', step: 0, channel: 'CODESparks Ops', link: '/approvals/apr_2', sent_to: everyone })
    const told = event(16, 'approval_admins_told', { approval_id: 'apr_2', step: 0, channel: 'CODESparks Ops', link: '/approvals/apr_2', admins: [person('alice', 'Alice')] })
    const failed = event(17, 'approval_reminder_failed', { approval_id: 'apr_2', step: 0, channel: 'CODESparks Ops', message: 'Teams answered 502' })
    const after = foldAll(asked, [sent, told, failed])
    expect(after.chat.slice(asked.chat.length).map((item) => lineOf(item, (id) => id, null))).toEqual([
      { speaker: { kind: 'platform' }, text: sent.summary, tone: 'plain' },
      { speaker: { kind: 'platform' }, text: told.summary, tone: 'plain' },
      { speaker: { kind: 'platform' }, text: failed.summary, tone: 'bad' },
    ])
    expect(line(after)).toEqual(line(asked))
    expect(after.phase).toEqual(asked.phase)
  })

  it('leaves out only the person who said yes, never someone who shares their name', () => {
    const twoBobs = [person('bob', 'Bob'), person('bob_2', 'Bob')]
    const asked2 = foldAll(replay(success, 12), [
      event(13, 'approval_requested', { approval_id: 'apr_2', steps, link: '/approvals/apr_2' }),
      event(14, 'approval_announced', { approval_id: 'apr_2', channel: 'CODESparks Ops', link: '/approvals/apr_2', sent_to: [twoBobs, twoBobs], sent_at: '2026-11-04T02:20:00Z' }),
    ])
    expect(line(asked2)[2]?.under).toEqual({ kind: 'sent', to: ['Bob', 'Bob'] })
    const second = fold(asked2, event(15, 'approval_decided', { approval_id: 'apr_2', step: 0, verdict: 'approve', by: 'bob' }, { kind: 'user', id: 'bob', display: 'Bob' }))
    expect(line(second)[2]?.under).toEqual({ kind: 'sent', to: ['Bob'] })
  })

  it('reads an older event with no names as sent to Teams, naming no one', () => {
    const older = fold(replay(success, 14), event(15, 'approval_announced', { approval_id: 'apr_01JB8', channel: 'CODESparks Ops', link: '/approvals/apr_01JB8' }))
    expect(line(older)[2]?.under).toEqual({ kind: 'sent', to: [] })
  })
})

describe('a run that was declined', () => {
  const model = replay(rejected)

  it('ends rejected, naming who declined and at which step', () => {
    expect(model.phase).toEqual({ state: 'rejected', by: 'bob', step: 0 })
    expect(model.written).toEqual([])
  })

  it('shows the gate as declined and the write as skipped, with no step after them', () => {
    expect(shape(line(model))).toEqual(['trigger:done:idle', 'agent:0:done:success', 'gate:no:idle', 'write:skip:idle'])
    expect(line(model)[3]?.under).toEqual({ kind: 'note', text: 'Nothing written' })
  })

  it('says who declined in the chat', () => {
    expect(model.chat.filter((item) => item.kind === 'decided' || item.kind === 'declined')).toMatchObject([
      { kind: 'decided', by: 'bob', verdict: 'decline' },
      { kind: 'declined' },
    ])
  })
})

describe('a run that failed', () => {
  const model = replay(failure)

  it('ends failed with the stage, reason and whether it can be retried', () => {
    expect(model.phase).toMatchObject({ state: 'failed', stage: 'working', reason: 'AgentError', retryable: true })
  })

  it('marks the agent that stopped and leaves the rest not reached', () => {
    expect(shape(line(model))).toEqual(['trigger:done:idle', 'agent:0:err:error', 'gate:todo:idle', 'write:todo:idle'])
  })

  it('lets the agent say what went wrong, and ends the chat with the stop', () => {
    const bad = model.chat.filter((item) => item.kind === 'said' && item.bad)
    expect(bad).toHaveLength(1)
    expect(bad[0]).toMatchObject({ speaker: { id: 'version_checker' } })
    expect(model.chat.at(-1)).toMatchObject({ kind: 'stopped', stage: 'working' })
  })

  it('marks the start step, not the step after it, when the run stopped before it got past its start', () => {
    const early = foldAll(emptyModel, [
      ...parsed(failure.slice(0, 2)),
      event(3, 'run_failed', { stage: 'pending', reason: 'DispatchFailed', retryable: false, message: 'n8n did not take the start: the workflow has no Start from the Portal block to start it' }),
    ])
    expect(shape(line(early))).toEqual(['trigger:err:idle', 'agent:0:todo:idle', 'gate:todo:idle', 'write:todo:idle'])
    expect(line(early)[1]?.agent, 'no agent was asked, so no face waits over the first agent step').toBeNull()
    expect(shape(line(early, null)), 'and without a plan, never the gate').toEqual(['trigger:err:idle', 'agent:0:todo:idle', 'gate:todo:idle', 'write:todo:idle'])
  })

  it('moves the stop off the start step once a retry starts again', () => {
    const early = foldAll(emptyModel, [
      ...parsed(failure.slice(0, 2)),
      event(3, 'run_failed', { stage: 'pending', reason: 'DispatchFailed', retryable: true, message: 'n8n did not take the start: n8n answered the start with 502' }),
      event(4, 'run_retried', { leg: 'work', attempt: 2 }, { kind: 'user', id: 'alice', display: 'Alice' }),
    ])
    expect(shape(line(early))[0]).toBe('trigger:done:idle')
  })
})

describe('a report to support', () => {
  const alice = { kind: 'user', id: 'alice', display: 'Alice' }
  const failed = replay(failure)
  const reported = fold(failed, event(15, 'support_reported', { request_id: 'trq_1', reported_by: 'alice' }, alice))

  it('is kept once for each request, with who made it, and says so in the activity once', () => {
    expect(reported.reports).toEqual([{ requestId: 'trq_1', by: 'alice' }])
    expect(reported.chat.at(-1)).toMatchObject({ kind: 'reported', by: 'alice', requestId: 'trq_1' })
    const again = fold(reported, event(16, 'support_reported', { request_id: 'trq_1', reported_by: 'alice' }, alice))
    expect(again.reports).toHaveLength(1)
    expect(again.chat.filter((item) => item.kind === 'reported')).toHaveLength(1)
  })

  it('leaves the run as it was, still stopped', () => {
    expect(reported.phase).toEqual(failed.phase)
    expect(reported.seq).toBe(15)
  })

  it('is forgotten when the run is retried, so a new stop can be reported again', () => {
    const retried = fold(reported, event(16, 'run_retried', { leg: 'work', attempt: 2 }, alice))
    expect(retried.reports).toEqual([])
  })
})

describe('a Tell block', () => {
  const done = replay(success)
  const next = done.seq + 1
  const posted = 'Posted to CODESparks Ops and emailed the team’s list.'

  it('says in the activity what it sent, in the platform\'s words, and leaves the run as it was', () => {
    const told = fold(done, event(next, 'told', { block: 'Tell the team', status: 'sent', line: posted }))
    expect(told.chat.at(-1)).toMatchObject({ kind: 'told', line: posted, bad: false })
    expect(told.phase).toEqual(done.phase)
  })

  it('marks a notice the flow did not confirm', () => {
    const line = 'Not confirmed: Teams answered 502. It is not sent again.'
    const told = fold(done, event(next, 'told', { block: 'Tell the team', status: 'not_confirmed', line }))
    expect(told.chat.at(-1)).toMatchObject({ kind: 'told', line, bad: true })
  })
})

describe('a key renewed after the version was deployed', () => {
  const done = replay(success)
  const said = "Jira’s key was renewed by Carol on 4 Dec, 10:02, after this version was deployed."
  const renewed = parseEvent(
    { run_id: 'run_01JB9', seq: done.seq + 1, ts: '2026-12-04T02:20:00Z', actor: { kind: 'platform', id: 'platform', display: 'Platform' }, summary: said, kind: 'key_renewed', data: { system: 'Jira', by: 'Carol', at: '2026-12-04T02:02:00Z' } },
    runId('run_01JB9'),
  )

  it('says so in the activity, in the platform\'s words, quietly, and leaves the run as it was', () => {
    if (!renewed.ok) throw new Error(renewed.problem)
    const model = fold(done, renewed.event)
    const item = model.chat.at(-1)
    expect(item && lineOf(item, (id) => id, null)).toEqual({ speaker: { kind: 'platform' }, text: said, tone: 'plain' })
    expect(model.phase).toEqual(done.phase)
  })
})

describe('a step nobody was asked at', () => {
  const said = 'Nobody was asked. 12 records, and it asks above 20.'
  const ASK_AND_WRITE: PlanBlock[] = [
    { key: 'ask', name: 'Ask an Approver', kind: 'approval', icon: 'gate' },
    { key: 'write', name: 'Make the approved changes', kind: 'write_action', icon: 'write' },
  ]
  const model = foldAll(emptyModel, [
    event(1, 'run_created', { started_by: 'alice', use_case_id: 'uc_1' }),
    event(2, 'not_asked', { step: 'Ask an Approver', records: 12, number: 20 }, undefined, undefined, said),
    event(3, 'run_succeeded', { outcome: 'written' }),
  ])

  it('says so in the platform\'s words, and never reads as approved', () => {
    const item = model.chat.find((entry) => entry.kind === 'notAsked')
    expect(item && lineOf(item, (id) => id, null)).toEqual({ speaker: { kind: 'platform' }, text: said, tone: 'plain' })
    expect(model.chat.some((entry) => entry.kind === 'decided')).toBe(false)
    expect(model.approvedBy).toEqual([])
    expect(line(model, ASK_AND_WRITE).find((station) => station.label === 'Ask an Approver')?.state).toBe('skip')
  })
})

describe('a Tell block that sent nothing', () => {
  /** Walkthrough 2, E-10: a test run's Tell said it would have posted and sent nothing, and the line drew it Done. */
  const READ_AND_TELL: PlanBlock[] = [
    { key: 'read', name: 'Read langgraph releases', kind: 'step', icon: 'read' },
    { key: 'tell', name: 'Post releases in Teams', kind: 'step', icon: 'write' },
  ]
  const ran = (status: string, line: string) =>
    foldAll(emptyModel, [
      event(1, 'run_created', { trigger: 'person', started_by: 'carol', use_case_id: 'uc_1', use_case_version: 1 }),
      event(2, 'told', { block: 'Post releases in Teams', status, line }),
      event(3, 'run_succeeded', { outcome: 'nothing_to_write' }),
    ])

  it('is never drawn Done, and says it sent nothing', () => {
    const stations = line(ran('would_have_sent', 'Would have posted to CODESparks Ops. Nothing was sent in a test run.'), READ_AND_TELL)
    expect(shape(stations)).toEqual(['trigger:done:idle', 'read:done:idle', 'tell:skip:idle'])
    expect(stations.at(-1)?.under).toEqual({ kind: 'note', text: 'Nothing sent' })
    expect(shape(line(ran('nothing_to_report', 'Nothing to report, so nothing was sent.'), READ_AND_TELL)).at(-1)).toBe('tell:skip:idle')
  })

  it('is drawn Done, with a note, once the practice Teams copy shows its card', () => {
    const stations = line(ran('posted_in_practice', 'Posted in CODESparks Ops, in the practice Teams copy. Nothing reaches the real Teams.'), READ_AND_TELL)
    expect(shape(stations).at(-1)).toBe('tell:done:idle')
    expect(stations.at(-1)?.under).toEqual({ kind: 'note', text: 'Posted in the practice Teams copy' })
  })

  it('is drawn Done once it sent', () => {
    expect(shape(line(ran('sent', 'Posted to CODESparks Ops.'), READ_AND_TELL)).at(-1)).toBe('tell:done:idle')
  })
})

describe('what the agents found', () => {
  it('is read from the step that closed their work, and stays after the run is decided', () => {
    expect(replay(success).found).toBe('LangGraph has a new release: 1.2.16.')
    expect(replay(success, 20).found).toBe('LangGraph has a new release: 1.2.16.')
    expect(replay(failure).found).toBe('')
  })

  it('starts again when the work is retried', () => {
    const alice = { kind: 'user', id: 'alice', display: 'Alice' }
    const retried = fold(replay(success.slice(0, 20)), event(21, 'run_retried', { leg: 'work', attempt: 2 }, alice))
    expect(retried.found).toBe('')
  })
})

describe('a retry', () => {
  const alice = { kind: 'user', id: 'alice', display: 'Alice' }
  const failed = replay(failure)
  const retried = fold(failed, event(15, 'run_retried', { leg: 'work', attempt: 2 }, alice))

  it('starts the work again, clearing the failure and the agents', () => {
    expect(retried.phase).toEqual({ state: 'pending' })
    expect(retried.failedAt).toBeNull()
    expect(retried.agents).toEqual([])
    expect(retried.retriedBy).toEqual(['alice'])
    expect(retried.chat.at(-1)).toMatchObject({ kind: 'retried', by: 'alice' })
    expect(shape(line(retried))).toEqual(['trigger:done:idle', 'agent:0:now:thinking', 'gate:todo:idle', 'write:todo:idle'])
  })

  it('times the step at work again from the retry', () => {
    expect(since(line(retried)[1])).toBe(at('2026-11-04T02:20:00Z'))
  })

  it('draws the second attempt as it goes', () => {
    const again = foldAll(retried, [
      event(16, 'agent_joined', { agent: { id: 'version_checker', display: 'Version checker' }, reason: 'again' }, { kind: 'agent', id: 'planner', display: 'Planner' }, '2026-11-04T02:20:04Z'),
      event(17, 'agent_step_started', { step: 'read_source' }, { kind: 'agent', id: 'version_checker', display: 'Version checker' }, '2026-11-04T02:20:05Z'),
    ])
    expect(again.phase.state).toBe('working')
    expect(shape(line(again)).slice(0, 2)).toEqual(['trigger:done:idle', 'agent:0:now:working'])
    expect(since(line(again)[1]), 'the step began at the retry, not when its agent came in').toBe(at('2026-11-04T02:20:00Z'))
  })

  it('after a failed write, carries on at the write without asking again', () => {
    const writeFailed = { ...failed, phase: { state: 'failed', stage: 'acting', reason: 'WriteFailed', retryable: true, message: '' } } as const
    const again = fold({ ...writeFailed, failedAt: { at: 'write' } }, event(15, 'run_retried', { leg: 'act', attempt: 2 }, alice))
    expect(again.phase).toEqual({ state: 'acting' })
    expect(again.spot).toEqual({ at: 'write' })
    expect(shape(line(again)).slice(2)).toEqual(['gate:done:idle', 'write:now:idle'])
  })
})

describe('events out of order or repeated', () => {
  const events = parsed(success)
  const atTwo = foldAll(emptyModel, events.slice(0, 2))

  it('ignores an event that skips ahead', () => {
    const third = events[3]
    if (!third) throw new Error('no fourth event')
    expect(fold(atTwo, third)).toBe(atTwo)
  })

  it('ignores an event it already has', () => {
    const second = events[1]
    if (!second) throw new Error('no second event')
    expect(fold(atTwo, second)).toBe(atTwo)
  })

  it('folds the whole run to the same model however often the backlog repeats', () => {
    expect(foldAll(foldAll(emptyModel, events), events)).toEqual(foldAll(emptyModel, events))
  })
})

describe('kinds the page does not draw', () => {
  const base = replay(success, 2)

  it('move only the cursor for a kind from a newer platform', () => {
    const next = fold(base, event(3, 'agent_did_something_new', { anything: 1 }))
    expect(next).toEqual({ ...base, seq: 3 })
  })

  it('move only the cursor for workflow plumbing', () => {
    const next = fold(base, event(3, 'step_started', { step: 'run_agents', n8n_execution_id: '41', try_number: 1 }))
    expect(next).toEqual({ ...base, seq: 3 })
  })

  it('move only the cursor for an outcome card that could not go to the channel that had the request', () => {
    const decided = replay(success)
    const note = event(decided.seq + 1, 'approval_outcome_not_posted', { approval_id: 'apr_01JB8', channel: 'CODESparks Ops' })
    expect(note.kind).toBe('approval_outcome_not_posted')
    expect(fold(decided, note)).toEqual({ ...decided, seq: decided.seq + 1 })
  })
})

describe('a check with nothing to write', () => {
  it('shows the gate and the write as skipped', () => {
    const model = foldAll(replay(success, 8), [event(9, 'run_succeeded', { outcome: 'nothing_to_write' })])
    expect(shape(line(model))).toEqual(['trigger:done:idle', 'agent:0:done:success', 'gate:skip:idle', 'write:skip:idle'])
  })
})

describe('a test run of a draft, which stops before the yes', () => {
  it('shows the gate and the write as not reached, with nothing written under the write', () => {
    const model = foldAll(replay(success, 8), [event(9, 'run_succeeded', { outcome: 'test_passed' })])
    const stations = line(model)
    expect(shape(stations)).toEqual(['trigger:done:idle', 'agent:0:done:success', 'gate:skip:idle', 'write:skip:idle'])
    expect(stations.at(-1)?.under, 'a test run never writes, and the line says so').toEqual({ kind: 'note', text: 'Nothing written' })
  })
})

describe('a run n8n skipped because an earlier run still waits for a yes', () => {
  const started = fold(emptyModel, event(1, 'run_created', { started_by: 'alice', use_case_id: 'uc_01', trigger: 'schedule' }))
  const linked = fold(started, event(2, 'execution_linked', { execution_id: '41', mode: 'trigger' }, { kind: 'workflow', id: 'n8n', display: 'Workflow engine' }))
  const model = fold(linked, event(3, 'run_skipped', { waiting_run_id: 'run_00' }))

  it('ends skipped: its trigger fired, and every step after it was skipped', () => {
    expect(linked.phase).toEqual({ state: 'pending' })
    expect(model.phase).toEqual({ state: 'skipped' })
    const [trigger, ...steps] = line(model)
    expect(trigger?.state).toBe('done')
    expect(steps.length).toBeGreaterThan(0)
    expect(steps.every((station) => station.state === 'skip')).toBe(true)
  })
})

describe('a run n8n waits on that ends with no answer, or that n8n lost after the yes', () => {
  const ended = (model: RunModel, key: string) => line(model).find((station) => station.key === key)?.state

  it('ends expired, with the gate and the write skipped', () => {
    const model = replay(expired)
    expect(model.phase).toEqual({ state: 'expired' })
    expect(isFinished(model.phase)).toBe(true)
    expect([ended(model, 'gate'), ended(model, 'write')]).toEqual(['skip', 'skip'])
  })

  it('ends lost after the yes, with nothing written', () => {
    const model = replay(lost)
    expect(model.phase).toEqual({ state: 'lost' })
    expect(isFinished(model.phase)).toBe(true)
    expect([ended(model, 'gate'), ended(model, 'write')]).toEqual(['done', 'skip'])
  })
})

describe('what a run found, for the page’s found line and plain steps', () => {
  const checker = { kind: 'agent', id: 'version_checker', display: 'Version checker' }

  it('keeps the newest release a card’s GitHub read found, and when it came out when the event says', () => {
    const read = event(1, 'agent_step_finished', { step: 'github_read_releases', result: { releases: 2, tags: ['0.165.0', '0.164.0'], newest_published_at: '2026-11-18T08:00:00Z' } }, checker)
    const model = foldAll(emptyModel, [read])
    expect(model.release).toEqual({ version: '0.165.0', at: '2026-11-18T08:00:00Z' })
    expect(model.chat.map((item) => item.kind)).toEqual(['checked'])
  })

  it('leaves the day out when the event carries none, and reads the software check’s newest release the same way', () => {
    expect(replay(card).release).toEqual({ version: '1.2.16', at: '2026-11-12T08:00:00Z' })
    expect(replay(success).release).toEqual({ version: '1.2.16', at: null })
  })

  it('has no release before the run read one, or when the read found none', () => {
    expect(replay(success, 5).release).toBeNull()
    const none = event(1, 'agent_step_finished', { step: 'github_read_releases', result: { releases: 0, tags: [] } }, checker)
    expect(foldAll(emptyModel, [none]).release).toBeNull()
  })

  it('adds a row for what the agents drafted, with how many and what they write', () => {
    const drafted = replay(success).chat.filter((item) => item.kind === 'drafted')
    expect(drafted).toMatchObject([{ kind: 'drafted', count: 1, connector: 'jira', operation: 'create_ticket' }])
  })
})

describe('a read that failed, and where each read came from', () => {
  const checker = { kind: 'agent', id: 'version_checker', display: 'Version checker' }
  const fold = (data: Record<string, unknown>, step = 'github_read_releases') => foldAll(emptyModel, [event(1, 'agent_step_finished', { step, result: data }, checker)])

  it('keeps what the agents reported as the model’s found text, and no longer as a log item', () => {
    const model = replay(success)
    expect(model.found).not.toBe('')
    expect(model.chat.some((item) => (item.kind as string) === 'found')).toBe(false)
  })

  it('says a card’s read that failed with its problem, source and repository, and finds no release in it', () => {
    const model = fold({ problem: 'GitHub couldn’t find that repository, or its key can’t see it.', source: 'GitHub', repo: 'fastapi/fastapi' })
    expect(model.release).toBeNull()
    expect(model.chat).toMatchObject([{ kind: 'checked', newest: null, problem: 'GitHub couldn’t find that repository, or its key can’t see it.', source: 'GitHub', software: 'fastapi/fastapi' }])
  })

  it('says a software check that could not read one as failed too, naming the software and where it looked', () => {
    const model = fold({ software_id: 'sw_1', state: 'cant_check', newest: null, software: 'Express', source: 'npm', problem: 'npm couldn’t find that package.' }, 'read_source')
    expect(model.chat).toMatchObject([{ kind: 'checked', newest: null, problem: 'npm couldn’t find that package.', source: 'npm', software: 'Express' }])
  })

  it('keeps a read that worked but could not be checked apart from a read that failed', () => {
    const model = fold({ software_id: 'sw_1', state: 'cant_check', newest: '1.2.16', software: 'FastAPI', source: 'GitHub', reason: 'Our version x is not a version number.' }, 'read_source')
    expect(model.chat).toMatchObject([{ kind: 'checked', problem: null, reason: 'Our version x is not a version number.', software: 'FastAPI' }])
    expect(model.release).toBeNull()
  })

  it('keeps a failed read apart from a read that found no release', () => {
    const none = fold({ releases: 0, tags: [], source: 'GitHub', repo: 'fastapi/fastapi' })
    expect(none.chat).toMatchObject([{ kind: 'checked', newest: null, problem: null }])
  })

  it('names where a good read came from, and which software', () => {
    const model = fold({ releases: 2, tags: ['0.165.0', '0.164.0'], source: 'GitHub', repo: 'fastapi/fastapi' })
    expect(model.chat).toMatchObject([{ kind: 'checked', newest: '0.165.0', problem: null, source: 'GitHub', software: 'fastapi/fastapi' }])
  })

  it('keeps what the software check made of the newest release: not newer than our version, or the first check (walk 10, minor 10)', () => {
    const model = fold({ software_id: 'sw_1', state: 'starting_point', newest: '1.2.25', software: 'LangGraph', source: 'GitHub' }, 'read_source')
    expect(model.chat).toMatchObject([{ kind: 'checked', newest: '1.2.25', state: 'starting_point' }])
    expect(fold({ releases: 1, tags: ['0.165.0'], source: 'GitHub', repo: 'fastapi/fastapi' }).chat).toMatchObject([{ kind: 'checked', state: null }])
  })
})

describe('a declined run of n8n blocks, once n8n’s record is in (walk 10, minor 2)', () => {
  const plan = planOf([
    { key: 'step_1', name: 'Edit Fields', kind: 'step' },
    { key: 'step_2', name: 'Ask an Approver', kind: 'approval' },
    { key: 'step_3', name: 'Edit Fields1', kind: 'step' },
  ])
  const bob = { kind: 'user', id: 'bob', display: 'Bob' }
  const steps = [{ index: 0, label: 'Team approver', status: 'open', post: 'waiting', sent_to: [], sent_at: null, decided_by: null, decided_at: null, reason: null }]
  const model = foldAll(emptyModel, [
    event(1, 'run_created', { started_by: 'carol', use_case_id: 'uc_nw8', trigger: 'person' }),
    event(2, 'approval_requested', { approval_id: 'apr_1', link: '/approvals/apr_1', steps }),
    event(3, 'approval_decided', { approval_id: 'apr_1', by: 'bob', step: 0, verdict: 'decline', digest: 'sha256:1' }, bob),
    event(4, 'run_rejected', { by: 'bob', step: 0, reason: null }),
  ])

  it('draws the Ask step declined, though n8n ran it, and the step after it not run', () => {
    const ran = { states: { 'Edit Fields': 'done' as const, 'Ask an Approver': 'done' as const }, from_n8n: true }
    expect(stationsOf(model, plan, STARTED, ran).map((s) => `${s.label}: ${s.state}`)).toEqual(['Started by Alice: done', 'Edit Fields: done', 'Ask an Approver: no', 'Edit Fields1: notrun'])
  })

  it('draws an approved Ask step done from the same record', () => {
    const yes = foldAll(emptyModel, [
      event(1, 'run_created', { started_by: 'carol', use_case_id: 'uc_nw8', trigger: 'person' }),
      event(2, 'approval_requested', { approval_id: 'apr_1', link: '/approvals/apr_1', steps }),
      event(3, 'approval_decided', { approval_id: 'apr_1', by: 'bob', step: 0, verdict: 'approve', digest: 'sha256:1' }, bob),
      event(4, 'run_succeeded', { outcome: 'nothing_to_write' }),
    ])
    const ran = { states: { 'Edit Fields': 'done' as const, 'Ask an Approver': 'done' as const, 'Edit Fields1': 'done' as const }, from_n8n: true }
    expect(stationsOf(yes, plan, STARTED, ran).map((s) => s.state)).toEqual(['done', 'done', 'done', 'done'])
  })
})

const liveModel = replay(liveCheck)

describe('a run the live check stopped', () => {
  it('keeps the check’s result and its words, and ends failed with the reason LiveCheck', () => {
    expect(liveModel.phase).toMatchObject({ state: 'failed', reason: 'LiveCheck', retryable: true })
    expect(liveModel.liveCheck).toEqual({ result: 'doesnt_fit', words: 'Jira project MOCK now needs Component/s on new tickets.' })
  })

  it('says "Stopped by the live check" under the first step, which is where nothing ran', () => {
    const [first] = stationsOf(liveModel, null, STARTED)
    expect(first?.state).toBe('err')
    expect(first?.under).toEqual({ kind: 'note', text: LIVE_CHECK_STEP })
  })

  it('logs the asking and the stop in the platform’s words, and no second "The run stopped."', () => {
    const lines = liveModel.chat.flatMap((item) => (item.kind === 'liveCheck' ? [item.line] : []))
    expect(lines).toEqual(['Asked Jira whether the ticket still fits.', 'Stopped before anything ran. Jira project MOCK now needs Component/s on new tickets.'])
    expect(liveModel.chat.some((item) => item.kind === 'stopped')).toBe(false)
    const said = liveModel.chat.filter((item) => item.kind === 'liveCheck').map((item) => lineOf(item, (id) => id, null))
    expect(said.map((line) => line.tone)).toEqual(['plain', 'bad'])
  })

  it('forgets the stop once the run is retried', () => {
    const retried = foldAll(emptyModel, [...parsed(liveCheck), event(6, 'run_retried', { leg: 'work', attempt: 2 }, { kind: 'user', id: 'alice', display: 'Alice' })])
    expect(retried.liveCheck).toBeNull()
  })
})

