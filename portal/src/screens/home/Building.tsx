import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from 'react'
import { useDeployPlanner, usePlannerDeploy } from '../../api/draftedQueries'
import { useUseCase } from '../../api/queries'
import { useSetUp, useUseCaseSimulateAgain, useUseCaseSimulation, type SetUp } from '../../api/workflowQueries'
import type { PlannerDeployView, UseCaseView } from '../../api/types'
import { WHAT_IT_CAN_DO_TITLE } from '../agents/agents'
import { AgentFace } from '../../ui/AgentFace'
import { ActionMenu } from '../../ui/ActionMenu'
import { Button } from '../../ui/Button'
import { Card } from '../../ui/Card'
import { Pill } from '../../ui/Pill'
import { IconCheck } from '../../ui/icons'
import { motionAllowed } from '../../ui/motion'
import { useShownInPanel } from '../../ui/sidePanel'
import { CheckLines } from '../drafted/ChecksBeforeDeploy'
import { deployLines, deployWords, goesAtOnce, type DeployLine } from '../drafted/drafted'
import { useSend } from '../drafted/SendDraft'
import { CHECK_AGAIN, PLATFORM_TEAM_FIXES } from '../drafted/send'
import { TestAgainButton } from './HomeItem'
import { RunLine } from '../run/RunLine'
import { emptyModel, stationsOf } from '../run/runModel'
import { planOf } from '../run/useRunStory'
import { scheduleShort } from '../run/words'
import { firstRunWhen } from '../workflows/times'
import { RUN_NOW_ONLY, runsOnlyByHand } from '../workflows/workflow'
import { UseCaseSimulation } from '../workflows/UseCaseSimulation'
import { buildLine, buildStage, draftPill, LINE_STEP_MS, notesOf, replayAt, shownOf, type BuildStage, type Replay } from './build'
import { APPROVES, approvesLine } from './approves'
import { useMainButton } from './primary'
import { PartsList, type Part } from './PartsList'
import { KEPT_DRAFT_STILL_SAVED } from './SavedDrafts'
import styles from './SetupCard.module.css'

/** A draft's one pill: Draft, Building, Waiting, Deploying, On or Declined. */
export function DraftPill({ label, tone }: { label: string; tone: ComponentProps<typeof Pill>['tone'] }) {
  return (
    <Pill tone={tone} data-draft-pill>
      {label}
    </Pill>
  )
}

/** The build log replayed with its real gaps, each line held at least the sketch's step. With reduced motion every line shows at once. */
export function useReplay(setUp: SetUp | undefined): Replay {
  const [now, setNow] = useState(() => Date.now())
  const replay = replayAt(setUp?.created.build_log ?? [], setUp?.at ?? 0, motionAllowed() ? LINE_STEP_MS : 0, now)
  useEffect(() => {
    if (replay.next === null) return
    const timer = setTimeout(() => setNow(Date.now()), Math.max(replay.next - Date.now(), 0))
    return () => clearTimeout(timer)
  }, [replay.next])
  return replay
}

/** Everything the card and the panel say about one set-up, from the same three sources: its log, where Deploy to live stands and the workflow. */
export interface Built {
  readonly setUp: SetUp | undefined
  readonly useCase: UseCaseView | undefined
  /** Where Deploy to live stands, as the platform answers. Undefined before it is read. */
  readonly planner: PlannerDeployView | undefined
  /** Either read failed, so whether Deploy to live may be pressed isn't known. */
  readonly unread: { readonly retry: () => void } | null
  readonly replay: Replay
  readonly stage: BuildStage
  /** The deploy's lines, in the words the drafted card and the approval page use. */
  readonly lines: readonly DeployLine[]
}

export function useBuilt(useCaseId: string): Built {
  const setUp = useSetUp(useCaseId)
  const read = useUseCase(useCaseId)
  const deploy = usePlannerDeploy(useCaseId)
  const useCase = read.data
  const planner = deploy.data
  const replay = useReplay(setUp)
  const unread = (read.isError && !useCase) || (deploy.isError && !planner) ? { retry: () => void Promise.all([read.refetch(), deploy.refetch()]) } : null
  return {
    setUp,
    useCase,
    planner,
    unread,
    replay,
    stage: buildStage(replay.done, planner, useCase?.state),
    lines: planner ? deployLines(besideTheRow(planner)) : [],
  }
}

/** What follows the deploy's own words once it is on: when it first runs, or that it runs only when someone presses Run now. */
function firstRunWords(useCase: UseCaseView | undefined, now: Date): string {
  const next = useCase?.next_run_at
  if (next) return `First run ${firstRunWhen(next, now, useCase.schedule?.time_zone)}.`
  return useCase && runsOnlyByHand(useCase) ? RUN_NOW_ONLY : ''
}

interface BuildingProps {
  readonly useCaseId: string
  readonly title: string
  /** What it understood, as words now: Watch, When, Then and each cross. */
  readonly parts: readonly Part[]
  readonly newAgents: readonly string[]
  readonly draftKept: boolean
}

/** The Approves row says why nobody has to approve a version that only reads, so the lines beside the button don't say it again (principle 7). */
const besideTheRow = (planner: PlannerDeployView): PlannerDeployView => (!planner.approval_off && planner.needs?.approvers === 0 ? { ...planner, needs: null } : planner)

/** The fourth row, from where Deploy to live stands. Left out until the platform has answered, since who has to approve it isn't known before. */
function approvesPart(planner: PlannerDeployView | undefined): Part[] {
  if (!planner) return []
  return [{ key: APPROVES, mark: 'ok', label: APPROVES, body: <span>{approvesLine(planner, planner.approval_steps)}</span> }]
}

/** The four rows, one line each: When, Does, Changes, then Approves, before any part the Planner couldn't do. */
const rowsOf = (parts: readonly Part[], approves: readonly Part[]): Part[] => {
  const crosses = parts.findIndex((part) => part.key.startsWith('cross-'))
  return crosses < 0 ? [...parts, ...approves] : [...parts.slice(0, crosses), ...approves, ...parts.slice(crosses)]
}

/**
 * The set-up card once Set up made the workflow as a Draft the platform keeps. Its lines appear as the build log says the blocks
 * were added, then Send for approval is its one button, or Deploy to live when nobody has to approve it (ADR 0066, ADR 0070). A press goes to the platform, which moves it into n8n, runs the deploy's own check
 * (it writes nothing) and turns it on, after an Approver's yes while approval is on. The card only presses and then reads, and says
 * On only once the platform says the workflow is on.
 */
export function Building({ useCaseId, title, parts, newAgents, draftKept }: BuildingProps) {
  const { setUp, useCase, planner, unread, replay, stage } = useBuilt(useCaseId)
  const beside = useShownInPanel({ kind: 'build', id: useCaseId })
  const [now] = useState(() => new Date())
  const deploy = useDeployPlanner(useCaseId)
  const practice = useUseCaseSimulation(useCaseId)
  const simulateAgain = useUseCaseSimulateAgain(useCaseId)
  const main = useMainButton()

  const log = setUp?.created.build_log ?? []
  const shown = shownOf(log, replay.lines, replay.done)
  const stations = stationsOf(emptyModel, planOf(useCase), useCase?.schedule ? scheduleShort(useCase.schedule) : 'Start')
  const line = buildLine(stations, log, shown, stage.kind === 'on')
  const notes = notesOf(replay.lines)
  const approves = replay.done ? approvesPart(planner) : []
  const said = planner ? deployWords(besideTheRow(planner)) : ''
  const canDeploy = planner?.can_deploy === true
  // With no digest the platform checks no version, so the card waits until it knows the one it drew.
  const drawn = useCase?.digest ?? null
  const simulation = practice.data?.simulation
  const send = useSend({
    simulation,
    atOnce: planner ? goesAtOnce(planner) : false,
    start: simulation?.can_try_again && practice.data ? () => simulateAgain.mutateAsync(practice.data.version) : null,
    read: () => practice.refetch().then((read) => read.data?.simulation),
    deploy: () => deploy.mutateAsync(drawn),
    // A Planner layout of our blocks is never refined (ADR 0054, section 7), so a failed check has no button, and the line says who fixes it.
    fix: null,
    change: null,
    noFix: { button: null, words: PLATFORM_TEAM_FIXES },
    variant: main,
    disabled: drawn === null,
  })
  // The deploy's own check on the real systems stopped: Check again, with no new approval, for 7 days (ADR 0061, amended 6 Dec 2026). After that the card is sent again.
  const passed = stage.kind === 'stopped' && useCase !== undefined ? (useCase.test_run_passed ?? null) : null
  const checkAgain = stage.kind === 'stopped' && useCase !== undefined && (useCase.test_run_refused ?? null) === null && passed === null
  const more = useRef<HTMLButtonElement>(null)
  const press = checkAgain ? (
    <TestAgainButton useCaseId={useCaseId} label={CHECK_AGAIN} primary={main === 'primary'} describedBy="" />
  ) : send.anyway ? (
    <>
      {send.button}
      <ActionMenu label="More" items={[send.anyway]} buttonRef={more} />
    </>
  ) : (
    send.button
  )

  let status: ReactNode
  let actions: ReactNode
  switch (unread ? 'unread' : stage.kind) {
    case 'unread':
      status = <span className={styles['bad']}>I couldn’t read the workflow just now, so it can’t be sent.</span>
      actions = <Button onClick={unread?.retry}>Try again</Button>
      break
    case 'laying_out':
      status = replay.lines.findLast((one) => one.kind === 'status')?.text ?? 'Starting…'
      break
    case 'ready':
      status = send.line ?? (said || (replay.lines.findLast((one) => one.kind === 'status')?.text ?? ''))
      actions = canDeploy ? press : undefined
      break
    case 'waiting':
      status = [send.line, said].filter(Boolean).join(' ')
      break
    case 'deploying':
      status = (
        <>
          <AgentFace id="tester" display="Tester" size={20} state="working" />
          {[send.line, said].filter(Boolean).join(' ')}
        </>
      )
      break
    case 'stopped':
    case 'declined':
      status = <span className={passed === null ? styles['bad'] : undefined}>{send.line ?? passed ?? said}</span>
      actions = canDeploy ? press : undefined
      break
    case 'on':
      status = (
        <span className={styles['good']}>
          <IconCheck size={15} />
          {[said, firstRunWords(useCase, now)].filter(Boolean).join(' ')}
        </span>
      )
      break
  }
  const pill = draftPill(stage)

  return (
    <Card title={title} pill={<DraftPill label={pill.label} tone={pill.tone} />} status={<span role="status">{status}</span>} actions={actions}>
      <PartsList parts={rowsOf(parts, approves)} short />
      {stage.kind === 'ready' || stage.kind === 'stopped' || stage.kind === 'declined' ? <CheckLines checks={planner?.checks ?? []} /> : null}
      {beside ? null : <RunLine stations={line.stations} arrivedLive={null} settled={null} small hidden={line.hidden} added={line.added} />}
      {notes.map((note) => (
        <p key={note} className={styles['note']}>
          <AgentFace id="safety_checker" display="Safety checker" size={20} state={stage.kind === 'laying_out' ? 'working' : 'success'} />
          {note}
        </p>
      ))}
      <UseCaseSimulation useCaseId={useCaseId} closing="deploy" />
      {newAgents.length > 0 ? <p className="muted">{newAgents.length === 1 ? `The ${newAgents[0] ?? ''} is saved under ${WHAT_IT_CAN_DO_TITLE}.` : `${newAgents.join(' and ')} are saved under ${WHAT_IT_CAN_DO_TITLE}.`}</p> : null}
      {draftKept ? <p className="muted">{KEPT_DRAFT_STILL_SAVED}</p> : null}
      {send.problem ? (
        <p className={styles['problem']} role="alert">
          {send.problem}
        </p>
      ) : null}
    </Card>
  )
}
