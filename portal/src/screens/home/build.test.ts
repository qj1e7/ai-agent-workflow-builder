import created from '@contracts/fixtures/builder/agent-use-case.off.created.json'
import draft from '@contracts/fixtures/builder/use-case.draft.json'
import approvalOff from '@contracts/fixtures/builder/planner-deploy.approval-off.json'
import declined from '@contracts/fixtures/builder/planner-deploy.declined.json'
import deploying from '@contracts/fixtures/builder/planner-deploy.deploying.json'
import on from '@contracts/fixtures/builder/planner-deploy.on.json'
import ready from '@contracts/fixtures/builder/planner-deploy.ready.json'
import testFailed from '@contracts/fixtures/builder/planner-deploy.test-failed.json'
import waiting from '@contracts/fixtures/builder/planner-deploy.waiting.json'
import { describe, expect, it } from 'vitest'
import type { BuildLineView, DeployView, N8nBlockView, PlannerDeployView, UseCaseView } from '../../api/types'
import { deployLines } from '../drafted/drafted'
import { emptyModel, stationsOf, type PlanBlock } from '../run/runModel'
import { buildLine, buildStage, canvasOf, checksOf, draftPill, lineTimes, notesOf, replayAt, statusOf } from './build'

const LOG = created.build_log as BuildLineView[]
const BLOCKS = created.blocks as N8nBlockView[]
const PLAN: PlanBlock[] = (draft as UseCaseView).plan.map(({ key, name, kind }) => ({ key, name, kind }))
const START = Date.parse('2026-11-14T03:00:00Z')
const PLANNER: Record<string, unknown> = { ready, 'approval-off': approvalOff, waiting, deploying, on, 'test-failed': testFailed, declined }

describe('the build log, replayed in order with its real gaps', () => {
  it('shows each line the sketch’s step after the one before, or after its real gap when that is longer', () => {
    const log: BuildLineView[] = [
      { at: '2026-11-02T01:00:00Z', kind: 'status', text: 'Adding blocks in n8n…' },
      { at: '2026-11-02T01:00:00.040Z', kind: 'check', text: 'The blocks fit together.' },
      { at: '2026-11-02T01:00:01.040Z', kind: 'status', text: 'Saved as a draft in n8n.' },
    ]
    expect(lineTimes(log, START, 320)).toEqual([START, START + 320, START + 1320])
  })

  it('shows every line at once with no motion', () => {
    expect(lineTimes(LOG, START, 0)).toEqual(LOG.map(() => START))
    expect(replayAt(LOG, START, 0, START)).toEqual({ lines: LOG, done: true, next: null })
  })

  it('shows only the lines whose time has come, and says when the next one is due', () => {
    const half = replayAt(LOG, START, 320, START + 330)
    expect(half.lines.map((line) => line.text)).toEqual(['Adding blocks in n8n…', 'The blocks fit together.'])
    expect(half.done).toBe(false)
    expect(half.next).toBe(START + 640)
    expect(replayAt(LOG, START, 320, START + 10_000).done).toBe(true)
  })
})

const planner = (name: string): PlannerDeployView => PLANNER[name] as PlannerDeployView

describe('where the set-up stands, from the replay, the platform’s deploy and the workflow', () => {
  it('lays out while the log replays or the deploy is unread, is ready before the first press, and is on only once the platform says so', () => {
    expect(buildStage(false, planner('ready'), 'draft')).toEqual({ kind: 'laying_out' })
    expect(buildStage(true, undefined, 'draft'), 'nothing is claimed before the deploy is read').toEqual({ kind: 'laying_out' })
    expect(buildStage(true, planner('ready'), 'draft')).toEqual({ kind: 'ready' })
    expect(buildStage(true, planner('on'), 'draft'), 'the deploy says on before the workflow is read again').toEqual({ kind: 'on' })
    expect(buildStage(true, planner('ready'), 'on'), 'a workflow that is on is on, whatever else is read').toEqual({ kind: 'on' })
  })

  it('waits for an Approver, is deployed, or ended with the deploy’s own words, each as the deploy says', () => {
    expect(buildStage(true, planner('waiting'), 'draft')).toEqual({ kind: 'waiting' })
    expect(buildStage(true, planner('deploying'), 'draft')).toEqual({ kind: 'deploying' })
    expect(buildStage(true, planner('test-failed'), 'draft')).toEqual({ kind: 'stopped' })
    expect(buildStage(true, planner('declined'), 'draft')).toEqual({ kind: 'declined' })
  })

  it('has a stage for every stage of a deploy, and treats a deploy n8n didn’t take as stopped, not as moving', () => {
    const stages = ['pressed', 'waiting', 'approved', 'approval_off', 'approval_not_needed', 'moved', 'tested', 'on', 'test_failed', 'failed', 'declined', 'withdrawn', 'expired'] as const
    for (const state of stages) expect(buildStage(true, { deploy: { ...(planner('deploying').deploy as DeployView), state, stuck: false } }, 'draft').kind, state).toBeDefined()
    expect(buildStage(true, { deploy: { ...(planner('deploying').deploy as DeployView), stuck: true } }, 'draft')).toEqual({ kind: 'stopped' })
  })

  it('has the drafted card’s pill for each stage, so the same words mean the same state', () => {
    const kinds = ['laying_out', 'ready', 'waiting', 'deploying', 'stopped', 'declined', 'on'] as const
    expect(kinds.map((kind) => draftPill({ kind }).label)).toEqual(['Building', 'Draft', 'Waiting for approval', 'Draft', 'Draft', 'Draft', 'Live'])
  })
})

describe('the build panel’s status line and checks', () => {
  const laid = { version: 1 }
  const said = (name: string) => deployLines(planner(name))

  it('says what the builder is doing from the log, then where Deploy to live stands in the card’s words, then what the platform says', () => {
    expect(statusOf({ kind: 'laying_out' }, [], laid)).toBe('Starting…')
    expect(statusOf({ kind: 'laying_out' }, LOG.slice(0, 3), laid)).toBe('Safety checker is checking the write…')
    expect(statusOf({ kind: 'ready' }, LOG, laid, said('ready')), 'the build log ends with its own ready line').toBe('Ready to deploy to live.')
    expect(statusOf({ kind: 'ready' }, LOG, laid, said('approval-off'))).toBe('Approval is off, so it goes live as soon as you deploy it.')
    expect(statusOf({ kind: 'waiting' }, LOG, laid, said('waiting'))).toBe('Waiting for an Approver. You can’t approve your own draft.')
    expect(statusOf({ kind: 'deploying' }, LOG, laid, said('deploying'))).toBe('It’s being deployed to live now.')
    expect(statusOf({ kind: 'on' }, LOG, laid, said('on'))).toBe('Live. Version 1, published in n8n.')
  })

  it('lists the checks the builder passed, from its log alone', () => {
    expect(checksOf(LOG.slice(0, 2))).toEqual([{ ok: true, text: 'The blocks fit together.' }])
    expect(checksOf(LOG)).toEqual([{ ok: true, text: 'The blocks fit together.' }])
  })

  it('gives the card the safety checker’s note once its line has shown', () => {
    expect(notesOf(LOG.slice(0, 3))).toEqual([])
    expect(notesOf(LOG)).toEqual(['I added an approval step. Before each ticket is made, an Approver must approve it in the Portal.'])
  })
})

describe('the canvas, drawn from the blocks and the log', () => {
  const laid = { laid: true, yes: true }

  it('hides every block until the log says they were added, and the yes until the safety checker’s note', () => {
    expect(Object.values(canvasOf(BLOCKS, LOG, { laid: false, yes: false }, false).nodes).every((state) => state === 'off')).toBe(true)
    const before = canvasOf(BLOCKS, LOG, { laid: true, yes: false }, false)
    expect(before.nodes['Ask an Approver']).toBe('off')
    expect(before.nodes['Read release']).toBe('idle')
    expect(before.edges['Newer?->Ask an Approver']).toBe('off')
    expect(canvasOf(BLOCKS, LOG, laid, false).nodes['Ask an Approver'], 'the yes the safety checker added is ringed').toBe('added')
  })

  it('ticks nothing, since the real test run is Deploy to live’s and its words come from the deploy', () => {
    const drawn = canvasOf(BLOCKS, LOG, laid, false)
    expect(Object.values(drawn.nodes).filter((state) => state === 'ok' || state === 'now')).toEqual([])
    expect(Object.values(drawn.edges).filter((state) => state === 'ok' || state === 'flow')).toEqual([])
  })

  it('drops the safety ring once the workflow is on', () => {
    expect(canvasOf(BLOCKS, LOG, laid, true).nodes['Ask an Approver']).toBe('idle')
  })
})

describe('the card’s line while it builds', () => {
  const stations = () => stationsOf(emptyModel, PLAN, 'Mon 8:00')

  it('hides every step until the blocks are added, then the yes until the note, with nothing ticked', () => {
    expect(buildLine(stations(), LOG, { laid: false, yes: false }, false).hidden).toEqual(new Set(['trigger', 'agent:0', 'gate', 'write']))
    const laid = buildLine(stations(), LOG, { laid: true, yes: false }, false)
    expect(laid.hidden).toEqual(new Set(['gate']))
    expect(laid.stations.map((station) => station.state)).toEqual(['todo', 'todo', 'todo', 'todo'])
    expect(laid.stations[0]?.icon, 'the line starts at the schedule').toBe('schedule')
    expect(buildLine(stations(), LOG, { laid: true, yes: true }, false).added).toBe('gate')
    expect(buildLine(stations(), [], { laid: true, yes: true }, false).added, 'no ring when the safety checker added nothing').toBeNull()
  })

  it('drops the ring once on', () => {
    expect(buildLine(stations(), LOG, { laid: true, yes: true }, true).added).toBeNull()
  })
})
