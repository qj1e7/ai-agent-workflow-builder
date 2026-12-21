import { useEffect, useId, useRef, useState, type RefObject } from 'react'
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router'
import { ApiError } from '../../api/client'
import { useErrorWords } from '../../api/context'
import { useDeployAgain, useDeployAgainPress, useDraftedList } from '../../api/draftedQueries'
import { newIdempotencyKey } from '../../api/idempotency'
import { useLatch } from '../../api/latch'
import { useDisplayName } from '../../api/people'
import { useMe, useRuns, useStartRun, useUseCase, useWatchlist } from '../../api/queries'
import { usePeopleList } from '../../api/settingsQueries'
import type { Me, UseCaseView } from '../../api/types'
import { useDeleteWorkflow, useMoveWorkflow, useRereadWorkflow, useRollback, useSaveWorkflowSchedule, useSweepOnFocus } from '../../api/workflowQueries'
import { OperatorsNote } from '../../shell/OperatorsNote'
import { PageHead } from '../../shell/PageHead'
import { tourMark } from '../../tour/mark'
import { ActionMenu, type MenuItem } from '../../ui/ActionMenu'
import { Button, ButtonLink } from '../../ui/Button'
import { Tabs } from '../../ui/Tabs'
import { ButtonEdit, ButtonPlay } from '../../ui/protoIcons'
import { changePath } from '../home/edit'

/** The chat's edit card changes only when a workflow runs, so the action says so. Steps change through a sandbox copy. */
const CHANGE_SCHEDULE = 'Change schedule'
import { draftedPath } from '../drafted/drafted'
import { useFocusAfterReread } from '../../ui/focus'
import { FROM_LIST } from '../../ui/fromList'
import { IconExternal, IconPause, IconPlay, IconTrash } from '../../ui/icons'
import { Toast, type ToastMessage } from '../../ui/Toast'
import { SoftwareRoute } from '../software/SoftwarePage'
import { bannerRepeatsThePage, leadsThePage, Note, StatusBanner } from './Banner'
import { useArrivalScroll } from './arrival'
import { FlowDiagram } from './FlowDiagram'
import { flowOf } from './flow'
import { useFlowRun } from './useFlowRun'
import { RecentRuns } from './RecentRuns'
import { backToVersionToast, SAVE_AGAIN, UNDO } from './n8nChange'
import { StatusPills } from './Status'
import { Overview } from './Overview'
import { PAGE_TABS, tabOf, type PageTab } from './pageTabs'
import { Versions } from './Versions'
import { useDraft } from './DraftActions'
import { UseCaseSimulation } from './UseCaseSimulation'
import { ChangeBanner, useOpenSandbox, WithdrawChange } from './Change'
import { SetN8nPasswordAfter } from './N8nLoginHint'
import { changeLink, leadingPress, sandboxOf } from './sandboxChange'
import { mayOpenInN8n } from '../liveCheckWords'
import { DEPLOY_AGAIN } from '../drafted/drafted'
import { useWorkflowChange } from '../../api/changeQueries'
import { useHome } from '../../api/homeQueries'
import {
  bannerOf,
  changeProblem,
  changeWords,
  controlsOf,
  isOff,
  isWatchlist,
  deleteWords,
  keysRenewed,
  leftOutWords,
  missedRunsWords,
  mayChangeSchedule,
  moreOf,
  movedBanner,
  nextRunWords,
  OPEN_IN_N8N,
  pageOf,
  placeOf,
  CHANGE_WAITS,
  wentLiveShort,
  nextRunLine,
  PLACES_IN_PAGE_ORDER,
  pressChange,
  pressRunNow,
  showsRunNow,
  putBackButton,
  putBackOf,
  putBackWords,
  REFRESH_MS,
  rereadWhenOutOfDate,
  runsOf,
  scheduleSavedWords,
  viewerOf,
  wentLiveWords,
  whoCanApprove,
  type Banner,
  type MoreKey,
  type PageButton,
  type Place,
  newestLiveRun,
  whenWords,
} from './workflow'
import { MovedRepositories } from './MovedRepositories'
import styles from './Workflows.module.css'

interface DeleteDialogProps {
  readonly name: string
  /** Null until the runs have loaded, when the dialog says nothing about them. */
  readonly pastRuns: number | null
  readonly busy: boolean
  readonly problem: string | null
  readonly onClose: () => void
  readonly onConfirm: () => void
}

function DeleteDialog({ name, pastRuns, busy, problem, onClose, onConfirm }: DeleteDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const titleId = useId()
  const textId = useId()
  useEffect(() => {
    const element = dialog.current
    if (element && !element.open) element.showModal()
    cancel.current?.focus()
  }, [])
  // The dialog's own close event arrives in a later task, after the next key press may have opened the menu behind it. So Escape and Cancel close it here and tell the page at once.
  const finish = () => {
    dialog.current?.close()
    onClose()
  }
  return (
    <dialog
      ref={dialog}
      className={styles['dialog']}
      role="alertdialog"
      aria-labelledby={titleId}
      aria-describedby={textId}
      onCancel={(event) => {
        event.preventDefault()
        finish()
      }}
    >
      <h2 id={titleId}>Delete {name}?</h2>
      <p id={textId}>{deleteWords(name, pastRuns)}</p>
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
      <div className={styles['btns']}>
        <Button ref={cancel} onClick={finish}>
          Cancel
        </Button>
        <Button variant="danger-outline" icon={IconTrash} loading={busy} onClick={onConfirm}>
          Delete workflow
        </Button>
      </div>
    </dialog>
  )
}

function useRunNow(useCaseId: string, refused: (error: unknown) => void) {
  const start = useStartRun()
  const latch = useLatch()
  const navigate = useNavigate()
  const [key, setKey] = useState(newIdempotencyKey)
  const open = (runId: string) => {
    setKey(newIdempotencyKey())
    void navigate(`/runs/${runId}`, { state: FROM_LIST })
  }
  const press = () => pressRunNow(latch, start.mutate, { useCaseId, idempotencyKey: key }, { open, refused })
  return { press, pending: start.isPending, error: start.error, reset: start.reset }
}

/** The control that took a press leaves the page, so focus follows to its replacement: Resume in the title row, or the More button. */
function useFocusAfterSwitch(state: UseCaseView['state'], more: RefObject<HTMLButtonElement | null>): (to: UseCaseView['state']) => void {
  const switchedTo = useRef<UseCaseView['state'] | null>(null)
  useEffect(() => {
    if (switchedTo.current !== state) return
    switchedTo.current = null
    const next = document.querySelector<HTMLElement>('main [data-place="switch"]')
    ;(next ?? more.current)?.focus()
  })
  return (to) => {
    switchedTo.current = to
  }
}

interface Said {
  readonly id: number
  readonly text: string
}

interface ViewProps {
  readonly useCase: UseCaseView
  readonly me: Me
  readonly now: Date
  readonly onReread: (pressed: Place) => void
}

function WorkflowView({ useCase, me, now, onReread }: ViewProps) {
  const id = useCase.use_case_id
  const runs = useRuns({ poll: REFRESH_MS, useCaseId: id })
  const nameOf = useDisplayName()
  const people = usePeopleList().data
  const words = useErrorWords()
  const navigate = useNavigate()
  const viewer = viewerOf(me)
  const move = useMoveWorkflow()
  const rollback = useRollback()
  const saveAgain = useSaveWorkflowSchedule(id)
  const removal = useDeleteWorkflow()
  const reread = useRereadWorkflow()
  const changes = useLatch()
  const rereadIfOutOfDate = rereadWhenOutOfDate(id, onReread, reread)
  const runNow = useRunNow(id, rereadIfOutOfDate('more'))
  const moreButton = useRef<HTMLButtonElement>(null)
  const [params, setParams] = useSearchParams()
  const tab = tabOf(params.get('tab'))
  const requestedStep = tab === 'steps' ? params.get('step') : null
  const showTab = (to: PageTab) =>
    setParams(
      (before) => {
        const next = new URLSearchParams(before)
        next.delete('step')
        next.delete('stepVersion')
        if (to === 'overview') next.delete('tab')
        else next.set('tab', to)
        return next
      },
      { replace: true },
    )
  const versionsPanel = useRef<HTMLDivElement>(null)
  const rolledBack = useRef(0)
  const [asking, setAsking] = useState(false)
  const [withdrawing, setWithdrawing] = useState(false)
  const [rollBacks, setRollBacks] = useState(0)
  const [problem, setProblem] = useState<string | null>(null)
  const [deleteProblem, setDeleteProblem] = useState<string | null>(null)
  const [said, setSaid] = useState<Said | null>(null)
  const focusAfterSwitch = useFocusAfterSwitch(useCase.state, moreButton)
  const n8nAccess = me.n8n_access === true
  const newest = useWorkflowChange(id)
  const sandbox = sandboxOf(newest)
  // Roll back to a version that needs two Approvers opens a change with no sandbox copy (ADR 0070), so its banner shows where no sandbox is linked too.
  const goesBack = newest.data?.change?.back_to != null ? newest.data : null
  const offer = sandbox.kind === 'offered' ? sandbox.offer : goesBack
  const openSandbox = useOpenSandbox(id)
  useArrivalScroll()
  useSweepOnFocus(viewer.operator, id)

  const recent = runsOf(runs.data ?? [], id)
  const flow = flowOf(useCase, useFlowRun(newestLiveRun(recent, useCase.version), (useCase.blocks?.length ?? 0) > 0), now, (approvers) => whoCanApprove(useCase, people, viewer.id, approvers))
  const selectedStep = params.get('stepVersion') === String(useCase.version) && flow.steps.some((step) => step.key === requestedStep) ? requestedStep : null
  // Steps colours only a run of this version. When only an older version ran, it says so and links to that run (F08).
  const olderRun = newestLiveRun(recent, useCase.version) ? undefined : newestLiveRun(recent)
  const paused = isOff(useCase.state)
  const isDraft = useCase.state === 'draft'
  const controls = controlsOf(useCase, viewer)
  // The watchlist's Run now checks its list, so it waits for software to check, and is never drawn dead.
  const watching = useWatchlist({ enabled: isWatchlist(useCase) })
  const nothingToCheck = isWatchlist(useCase) && (watching.data?.software.length ?? 0) === 0
  // The chat's edit card changes when it runs, the one thing the platform changes in a saved workflow. The watchlist and one made in n8n have their own places for it.
  const mayChange = mayChangeSchedule(useCase, viewer)
  const outside = useCase.state === 'changed_outside'
  const again = useDeployAgain(id, outside)
  const deployAgain = useDeployAgainPress(id)
  const base = bannerOf({ useCase, viewer, now, nameOf, sandbox: sandbox.kind === 'offered' })
  const banner = outside && !again.isError ? movedBanner(base, again.data ?? null, useCase.changed_outside ?? [], viewer) : base
  const wentLive = isDraft ? null : wentLiveWords(useCase, now, nameOf)
  const howLive = isDraft ? null : wentLiveShort(useCase, nameOf)
  const draft = useDraft(useCase, viewer)
  // A draft that waits for an Approver says so, and an Approver who may decide it gets the way to its approval page (walk, 12 Dec 2026).
  const waitsForMe = isDraft && useCase.deploy_waiting === true && useCase.drafted_id != null && !viewer.operator
  const deciding = useHome({ enabled: waitsForMe }).data?.deploy_approvals.find((item) => item.drafted_id === useCase.drafted_id)
  const waiting = offer?.change && offer.change.state === 'sent' ? offer.change : null
  const mayOpenN8n = mayOpenInN8n({ n8nAccess, operator: viewer.operator, canChange: offer?.can_change === true })
  const page = pageOf({ banner, viewer, state: useCase.state, mayChange, changeWaits: !isDraft && waiting?.approval_id ? changeLink(waiting.approval_id) : null, liveCheck: useCase.live_check ?? null, mayOpenN8n })
  // A draft's one button is the Planner's card's, from useDraft, so only a workflow that isn't a draft has a page button here.
  const button = isDraft ? null : page.button
  // A change's Done or Deploy to live takes the main button only where the page has none of its own.
  const changeLeads = offer !== null && leadingPress(offer.change) !== null && (isDraft ? !leadsThePage(banner.action) : button === null)
  // Open in n8n is the page's button when the live check says so, so it is not in More too (principle 7).
  const canOpenN8n = mayOpenN8n && button?.kind !== 'n8n'
  const mayRollBack = viewer.operator && !isDraft && useCase.version >= 2
  // A live workflow's banner that only says it is live and when it runs gives way to this line under the title. Any other state keeps its box.
  const nextRun = !isDraft && banner.calm === true ? nextRunLine(useCase, now) : null
  const missed = missedRunsWords(useCase)

  // Roll back goes to a version, so it opens Versions and runs at the versions, where each one has its own Roll back.
  useEffect(() => {
    if (rollBacks === 0 || rolledBack.current === rollBacks) return
    if (tab !== 'history') {
      showTab('history')
      return
    }
    rolledBack.current = rollBacks
    versionsPanel.current?.querySelector<HTMLElement>('[data-version] button')?.focus()
    // showTab only changes the address, so it is not a reason to run again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rollBacks, tab])

  function pauseOrResume(what: 'pause' | 'resume') {
    pressChange(changes, (outcome) => move.mutate({ move: what, useCaseId: id }, outcome), {
      onSuccess: (view: UseCaseView) => {
        setProblem(null)
        runNow.reset()
        focusAfterSwitch(view.state)
        setSaid((before) => ({ id: (before?.id ?? 0) + 1, text: changeWords(what, view, now) }))
      },
      onError: (error) => {
        rereadIfOutOfDate('switch')(error)
        setProblem(changeProblem(what, useCase.name, error, words))
      },
    })
  }

  function putBack() {
    pressChange(changes, (outcome) => move.mutate({ move: 'put-back', useCaseId: id }, outcome), {
      onSuccess: (view: UseCaseView) => {
        setProblem(null)
        setSaid((before) => ({ id: (before?.id ?? 0) + 1, text: putBackWords(view, putBackOf(useCase)) }))
      },
      onError: (error) => {
        rereadIfOutOfDate('switch')(error)
        setProblem(words(error))
      },
    })
  }

  function deployLiveAgain() {
    pressChange(changes, (outcome) => deployAgain.mutate(undefined, outcome), {
      onSuccess: () => setProblem(null),
      onError: (error) => {
        rereadIfOutOfDate('switch')(error)
        setProblem(words(error))
      },
    })
  }

  function republish(action: Extract<NonNullable<typeof banner.action>, { kind: 'undo' | 'resave' }>) {
    const answers = (toast: (view: UseCaseView) => string) => ({
      onSuccess: (view: UseCaseView) => {
        setProblem(null)
        setSaid((before) => ({ id: (before?.id ?? 0) + 1, text: toast(view) }))
      },
      onError: (error: unknown) => {
        rereadIfOutOfDate('switch')(error)
        setProblem(words(error))
      },
    })
    const send = { useCaseId: id, inUse: useCase.version, via: 'page' } as const
    if (action.kind === 'resave') saveAgain.mutate({ day: action.day, at: action.at, expected_version: useCase.version, expected_schedule: { day: action.day, at: action.at } }, answers((view) => scheduleSavedWords(view, now)))
    else rollback.mutate({ ...send, version: action.to }, answers((view) => backToVersionToast(action.to, view.version)))
  }

  function confirmDelete() {
    pressChange(changes, (outcome) => removal.mutate(id, outcome), {
      onSuccess: () => void navigate('/workflows', { state: { deleted: { id, name: useCase.name } } }),
      onError: (error) => {
        rereadIfOutOfDate('more')(error)
        setDeleteProblem(changeProblem('delete', useCase.name, error, words))
      },
    })
  }

  const nothingToRun = showsRunNow(useCase, viewer) && nothingToCheck
  const MENU: Record<MoreKey, MenuItem> = {
    run: { key: 'run', label: 'Run now', icon: IconPlay, onSelect: runNow.press },
    pause: { key: 'pause', label: 'Pause', icon: IconPause, onSelect: () => pauseOrResume('pause') },
    change: { key: 'change', label: CHANGE_SCHEDULE, onSelect: () => void navigate(changePath(id)) },
    roll: { key: 'roll', label: 'Roll back', onSelect: () => setRollBacks((times) => times + 1) },
    withdraw: { key: 'withdraw', label: 'Withdraw', onSelect: () => setWithdrawing(true) },
    n8n: { key: 'n8n', label: OPEN_IN_N8N, icon: IconExternal, onSelect: () => openSandbox.press() },
    delete: {
      key: 'delete',
      label: 'Delete',
      icon: IconTrash,
      danger: true,
      onSelect: () => {
        setDeleteProblem(null)
        setAsking(true)
      },
    },
  }
  const items = moreOf({ controls, nothingToRun, changeIsButton: button?.kind === 'change' || draft?.changeIsButton === true, mayChange, mayRollBack, canWithdraw: !isDraft && waiting?.can_discard === true && viewer.operator, canOpenN8n }).map((key) => MENU[key])
  // Send anyway sits in More while a practice result stopped the press, so a result never blocks a deploy.
  if (draft?.anyway) items.unshift(draft.anyway)
  // The prototype's layout: Change is the one secondary button, and the primary is Resume, or Run now on a live workflow. The menu keeps the rest, with Delete last.
  const runLeads = button?.kind === 'change' && items.some((item) => item.key === 'run')
  const changeBeside = button?.kind === 'change' || (button?.kind === 'resume' && items.some((item) => item.key === 'change'))
  const menuItems = items.filter((item) => !(runLeads && item.key === 'run') && !(changeBeside && item.key === 'change'))

  const say = (text: string) => setSaid((before) => ({ id: (before?.id ?? 0) + 1, text }))
  // The Software watchlist is a workflow like the rest. Its list, and each software's page, are drawn inside it.
  const listed = isWatchlist(useCase)
  const software = params.get('software')
  if (listed && software !== null) return <SoftwareRoute now={now} rowId={software} />
  const message: ToastMessage | null = said ? { id: said.id, text: said.text } : null
  // A draft keeps the banner it had. Any other workflow's one sentence is the page's line, with the banner's notes under it.
  const draftBanner = isDraft && !bannerRepeatsThePage(banner, useCase)
  const changeBanner = offer ? <ChangeBanner useCaseId={id} offer={offer} primary={changeLeads} say={say} /> : null
  // A change that is only open is one of the short notes under the sentence. Any other change leads the page.
  const openChange = offer?.change?.state === 'open'
  return (
    <>
      <div className={styles['head']}>
        <div className={styles['titleBlock']}>
          <h1 tabIndex={-1}>{useCase.name}</h1>
          <p className={styles['byline']}>
            Version {useCase.version} · owned by {nameOf(useCase.owner)}
            {howLive ? ` · ${howLive}` : ''}
          </p>
        </div>
        <div className={styles['titleActions']}>
          {draft?.buttons}
          {deciding ? <ButtonLink to={deciding.link}>Review</ButtonLink> : null}
          {changeBeside ? (
            <ButtonLink to={changePath(id)} variant={runLeads || button?.kind === 'resume' ? 'secondary' : 'primary'} icon={ButtonEdit}>
              {CHANGE_SCHEDULE}
            </ButtonLink>
          ) : null}
          {runLeads ? (
            <Button variant="primary" icon={ButtonPlay} loading={runNow.pending} onClick={runNow.press}>
              Run now
            </Button>
          ) : null}
          {button && button.kind !== 'change' ? (
            <PageButtonView
              button={button}
              busy={{ resuming: move.isPending, republishing: rollback.isPending || saveAgain.isPending, deployingAgain: deployAgain.isPending }}
              act={{ resume: () => pauseOrResume('resume'), republish, putBack, deployAgain: deployLiveAgain, openN8n: openSandbox.press }}
              to={{ run: (runId) => `/runs/${runId}`, change: changePath(id) }}
            />
          ) : null}
          {menuItems.length > 0 ? <ActionMenu label="More" iconOnly items={menuItems} buttonRef={moreButton} busy={runNow.pending} place={placeOf('delete')} /> : null}
        </div>
      </div>
      <div className={styles['stateBlock']}>
        <div className={styles['stateLine']}>
          <StatusPills useCase={useCase} />
          {useCase.schedule ? <span className={styles['sub']}>{whenWords(useCase).words}</span> : null}
        </div>
        {nextRun ? (
          <p className={styles['nextRun']} data-next-run>
            {nextRun}
          </p>
        ) : null}
        {missed ? (
          <p className={styles['nextRun']} data-missed-runs>
            {missed}
          </p>
        ) : null}
      </div>
      {openChange ? null : changeBanner}
      {withdrawing && waiting ? <WithdrawChange useCaseId={id} change={waiting} say={say} onClose={() => setWithdrawing(false)} /> : null}
      {/* A waiting change's banner already says it waits, with See what changed, so the status line doesn't say that twice (principle 7). A reason that blocks the workflow still shows (ADR 0066, amended 13 Dec 2026, point 4). */}
      {isDraft || page.calm || (waiting && page.line === CHANGE_WAITS) ? null : (
        <StatusBanner banner={{ ...banner, text: page.line, tone: page.tone, action: null }} resuming={false} onResume={() => undefined} />
      )}
      {leftOutWords(useCase) ? <Note>{leftOutWords(useCase)}</Note> : null}
      <MovedRepositories useCase={useCase} operator={viewer.operator} />
      {keysRenewed(useCase, now).map((key) => (
        <Note key={key.system}>
          <b>{key.system}</b> {key.words}
        </Note>
      ))}
      {openChange ? changeBanner : null}
      {viewer.operator ? null : (
        <p className={styles['opsNote']}>
          <OperatorsNote what="this workflow" />
        </p>
      )}
      {draft ? (
        <p className={`muted ${styles['draftWords'] ?? ''}`} id={draft.wordsId} hidden={draft.words === ''}>
          {draft.words}
        </p>
      ) : null}
      {draft?.checks ? <div className={styles['draftWords']}>{draft.checks}</div> : null}
      {draftBanner ? (
        <StatusBanner banner={{ ...banner, action: null }} resuming={false} onResume={() => undefined} />
      ) : null}
      {useCase.moving_to_n8n ? (
        <p className="muted" role="status">
          Moving to n8n after this run.
        </p>
      ) : null}
      {runNow.error ? (
        <p className={styles['problem']} role="alert">
          {words(runNow.error)}
        </p>
      ) : null}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
      {openSandbox.problem ? (
        <p className={styles['problem']} role="alert">
          {openSandbox.problem}
          <SetN8nPasswordAfter problem={openSandbox.problem} />
        </p>
      ) : null}
      {draft?.problem}
      <div {...tourMark('workflow-history')}>
        <Tabs label="Workflow sections" tabs={PAGE_TABS.map(([value, label]) => ({ value, label }))} value={tab} onChange={showTab} />
      </div>
      {/* The sentence Explain answers with, so the chat and the page say the same thing (principle 7). */}
      <div className={styles['panel']} hidden={tab !== 'overview'} data-panel="overview">
        <Overview useCase={useCase} />
        {listed ? <SoftwareRoute now={now} rowId={null} /> : null}
      </div>
      <div className={styles['panel']} hidden={tab !== 'steps'} data-panel="steps">
        {requestedStep && !selectedStep ? <Note>This link points to a step that isn’t available in this version. Check the Overview for the current steps.</Note> : null}
        <FlowDiagram flow={flow} selectedStep={selectedStep} />
        {olderRun ? (
          <p className={styles['wentLive']}>
            No live runs of version {String(useCase.version)} yet. <Link to={`/runs/${olderRun.run_id}`}>See the last run, of version {String(olderRun.use_case_version)}</Link>
          </p>
        ) : null}
      </div>
      <div className={styles['panel']} hidden={tab !== 'history'} data-panel="history" ref={versionsPanel}>
        {wentLive ? <p className={styles['wentLive']}>{wentLive}</p> : null}
        <div className={useCase.version >= 2 ? styles['duo'] : undefined}>
          {runs.data ? (
            <RecentRuns runs={recent} now={now} nameOf={nameOf} firstRun={useCase.next_run_at && !paused ? nextRunWords(useCase, now) : null} />
          ) : (
            <section className={styles['section']}>
              <h2>Recent runs</h2>
              {runs.isError ? (
                <p>
                  The runs could not be loaded. <Button onClick={() => void runs.refetch()}>Try again</Button>
                </p>
              ) : (
                <p className="muted" role="status">
                  Loading the runs
                </p>
              )}
            </section>
          )}
          {useCase.version >= 2 ? <Versions useCase={useCase} now={now} nameOf={nameOf} operator={viewer.operator} say={say} /> : null}
        </div>
      </div>
      {isDraft ? <UseCaseSimulation useCaseId={id} onWorkflowPage testLineShown={draft !== null} /> : null}
      {asking ? (
        <DeleteDialog
          name={useCase.name}
          pastRuns={runs.data ? recent.length : null}
          busy={removal.isPending}
          problem={deleteProblem}
          onClose={() => {
            setAsking(false)
            moreButton.current?.focus()
          }}
          onConfirm={confirmDelete}
        />
      ) : null}
      <Toast message={message} onDismiss={() => setSaid(null)} focusAfter={() => document.querySelector<HTMLElement>('main h1')} />
    </>
  )
}

interface PageButtonProps {
  readonly button: PageButton
  readonly busy: { readonly resuming: boolean; readonly republishing: boolean; readonly deployingAgain: boolean }
  readonly act: {
    readonly resume: () => void
    readonly republish: (action: Extract<NonNullable<Banner['action']>, { kind: 'undo' | 'resave' }>) => void
    readonly putBack: () => void
    readonly deployAgain: () => void
    readonly openN8n: () => void
  }
  readonly to: { readonly run: (runId: string) => string; readonly change: string }
}

/** The one button of the page, by state (ADR 0066, point 4). It is the page's only primary button. */
function PageButtonView({ button, busy, act, to }: PageButtonProps) {
  switch (button.kind) {
    case 'resume':
      return (
        <Button variant="primary" icon={ButtonPlay} data-place="switch" loading={busy.resuming} onClick={act.resume}>
          Resume
        </Button>
      )
    case 'open':
      return (
        <ButtonLink to={to.run(button.runId)} variant="primary">
          Open the run
        </ButtonLink>
      )
    case 'decide':
      return (
        <ButtonLink to={to.run(button.runId)} variant="primary">
          Review and decide
        </ButtonLink>
      )
    case 'undo':
      return (
        <Button variant="primary" loading={busy.republishing} onClick={() => act.republish(button)}>
          {UNDO}
        </Button>
      )
    case 'resave':
      return (
        <Button variant="primary" loading={busy.republishing} onClick={() => act.republish(button)}>
          {SAVE_AGAIN}
        </Button>
      )
    case 'putback':
      return (
        <Button variant="primary" loading={busy.resuming} onClick={act.putBack}>
          {putBackButton(button.of)}
        </Button>
      )
    case 'deployagain':
      return (
        <Button variant="primary" loading={busy.deployingAgain} onClick={act.deployAgain}>
          {DEPLOY_AGAIN}
        </Button>
      )
    case 'n8n':
      return (
        <Button variant="primary" icon={IconExternal} onClick={act.openN8n}>
          {OPEN_IN_N8N}
          <span className="visually-hidden"> (opens in a new tab)</span>
        </Button>
      )
    case 'review':
      return (
        <ButtonLink to={button.to} variant="primary">
          Review
        </ButtonLink>
      )
    case 'change':
      return (
        <ButtonLink to={to.change} variant="primary">
          {CHANGE_SCHEDULE}
        </ButtonLink>
      )
  }
}

function notFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

function WorkflowLoader({ useCaseId, now }: { useCaseId: string; now: Date }) {
  const me = useMe()
  const operator = me.data ? viewerOf(me.data).operator : null
  // Until it is set up, a drafted workflow's id is no workflow's, yet its Sticky Note in n8n links here: its card opens in the chat.
  // An Operator's draft is looked up first, so the workflow is asked for only when no draft becomes it, and no request fails on the way.
  const drafted = useDraftedList({ enabled: operator === true, useCaseId })
  const noDraft = operator === false || drafted.isError || drafted.data?.length === 0
  const useCase = useUseCase(useCaseId, noDraft, { poll: REFRESH_MS })
  const shown = useCase.data && me.data && !useCase.isError ? controlsOf(useCase.data, viewerOf(me.data)).map(placeOf) : []
  const refocus = useFocusAfterReread(PLACES_IN_PAGE_ORDER, shown, Math.max(useCase.dataUpdatedAt, useCase.errorUpdatedAt))
  const draft = drafted.data?.[0]
  if (draft && !useCase.data) return <Navigate to={draftedPath(draft.drafted_id)} replace />
  const failed = noDraft && useCase.isError
  if (failed && notFound(useCase.error)) {
    return (
      <>
        <PageHead heading="Workflow not found" lead="It is not on the list. It may have been deleted." />
        <p>
          <Link to="/workflows">Go to Workflows</Link>
        </p>
      </>
    )
  }
  if (failed || me.isError) {
    return (
      <>
        <PageHead heading="Could not load the workflow" lead="The platform did not answer as it should." />
        <Button onClick={() => void Promise.all([useCase.refetch(), me.refetch()])}>Try again</Button>
      </>
    )
  }
  if (!useCase.data || !me.data) {
    return (
      <p className="muted" role="status">
        Loading the workflow
      </p>
    )
  }
  return <WorkflowView useCase={useCase.data} me={me.data} now={now} onReread={refocus} />
}

export function WorkflowRoute({ now }: { now: Date }) {
  const { useCaseId = '' } = useParams()
  return <WorkflowLoader key={useCaseId} useCaseId={useCaseId} now={now} />
}
