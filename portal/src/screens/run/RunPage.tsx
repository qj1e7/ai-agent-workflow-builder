import { useEffect, useRef, useState, type RefObject } from 'react'
import { Link, useParams } from 'react-router'
import { ApiError } from '../../api/client'
import { useErrorWords, useSession } from '../../api/context'
import { awaitsFirstAnswer, useApproval, useRun, useUseCase } from '../../api/queries'
import { useNow } from '../../api/ticking'
import type { RunView, UseCaseView } from '../../api/types'
import { PageHead } from '../../shell/PageHead'
import { PRODUCT } from '../../shell/product'
import { Button } from '../../ui/Button'
import { Toast, type ToastMessage } from '../../ui/Toast'
import { useFromChat } from '../../ui/fromChat'
import { motionAllowed } from '../../ui/motion'
import { nextRunOf, workflowPath } from '../workflows/workflow'
import { DECISION_ID, DecisionArea } from './Chat'
import { FixSection, useFixLeads } from './FixPanel'
import { foundLine, holdsARequest, plannerTookPart, ranWords, statusOf } from './happened'
import { Ran } from './Ran'
import { History } from './History'
import { useMayOpenInN8n } from '../home/HomeItem'
import { RunMore } from './RunMore'
import { stoppedActions } from '../home/home'
import { canDecideNow, partyOf, useDecision } from './decision'
import { POLL_FAILED_MS, useReconnectWhenBehind } from './follow'
import { useLiveRun, type LiveRun } from './liveRun'
import { Outcome, StopAnswers, StopNext } from './Outcome'
import { useQuestions } from './questions'
import { RunDecision } from './RunDecision'
import { LiveCheckStop, opensN8nFor } from './LiveCheckStop'
import { RunStage } from './RunStage'
import { RunSteps } from './RunSteps'
import { approvalStatusWords, askedLine, startedLine, statusWordsOf, stoppedWords, withFound } from './runHead'
import { STOPPED_BEFORE } from '../liveCheckWords'
import { StatusBox } from './StatusBox'
import { RunBody } from './RunBody'
import { TroubleCard } from './TroubleCard'
import { WhatChanged } from './WhatChanged'
import { RunPill } from './RunPill'
import { RunPlaceContext, type RunPlace } from './place'
import { isFinished } from './runModel'
import { troubleFaceOf } from './troubleFace'
import { IconChevronLeft } from '../../ui/icons'
import { historyOpen, WORKING } from './historyOpen'
import { landingOf, scrollsToDecision } from './landing'
import { useRunStory } from './useRunStory'
import { testAgainOf } from './testAgain'
import { announcementOf, BACK_TO_WORKFLOW, declinedNext, declinedNowWords, feedTroubleOf, logRowsOf, messageRowsOf, RUN_MISSING, RUN_PROBLEM, stageWords } from './words'
import styles from './RunPage.module.css'

/** The status box on an earlier request's page: the run has moved on to a newer request, so this one asks nothing of anyone. */
const EARLIER_REQUEST_STATUS = { heading: 'An earlier request on this run', line: 'This request takes no decision now.', tone: 'quiet' } as const

function notFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

function Loading() {
  return (
    <p className="muted" role="status">
      Loading the run
    </p>
  )
}

function Stopped({ heading, lead }: { heading: string; lead: string }) {
  return (
    <>
      <PageHead heading={heading} lead={lead} />
      <p>
        <Link to="/">Go to Home</Link>
      </p>
    </>
  )
}

function Missing({ what }: { what: 'run' | 'approval' }) {
  return what === 'run' ? <Stopped {...RUN_MISSING} /> : <Stopped heading="Approval not found" lead="There is no approval at this address." />
}

function Problem({ onRetry }: { onRetry: () => void }) {
  return (
    <>
      <PageHead {...RUN_PROBLEM} />
      <Button onClick={onRetry}>Try again</Button>
    </>
  )
}

function FeedNotReady({ connection, onRetry }: { connection: LiveRun['connection']; onRetry: () => void }) {
  const { kind } = useSession()
  const trouble = feedTroubleOf(connection, kind)
  switch (trouble.kind) {
    case 'loading':
      return <Loading />
    case 'waiting':
      return (
        <p className="muted" role="status">
          {trouble.words}
        </p>
      )
    case 'stop':
      return <Stopped heading={trouble.heading} lead={trouble.lead} />
    case 'retry':
      return <Problem onRetry={onRetry} />
  }
}

export function RunRoute() {
  const { runId = '' } = useParams()
  return <RunPage key={runId} runId={runId} pinnedApprovalId={null} />
}

export function ApprovalRoute() {
  const { approvalId = '' } = useParams()
  const approval = useApproval(approvalId)
  if (approval.isPending) return <Loading />
  if (approval.isError) return notFound(approval.error) ? <Missing what="approval" /> : <Problem onRetry={() => void approval.refetch()} />
  // Keyed by the request, so moving between two requests on one run starts each page clean (review F01).
  return <RunPage key={approvalId} runId={approval.data.run_id} pinnedApprovalId={approvalId} />
}

/** The approval link's own request, or null on a run's page. A page opened from an approval link shows that request and no other. */
function RunPage({ runId, pinnedApprovalId }: { runId: string; pinnedApprovalId: string | null }) {
  const run = useRun(runId)
  if (run.isError) return notFound(run.error) ? <Missing what="run" /> : <Problem onRetry={() => void run.refetch()} />
  if (!run.data) return <Loading />
  return <LiveRunPage run={run.data} pinnedApprovalId={pinnedApprovalId} />
}

/** Where the request's card goes while it can't be drawn: loading, or a failed read with Try again, never loading for ever (review F19). */
export function ApprovalNotRead({ failed, words, onRetry }: { failed: boolean; words: string; onRetry: () => void }) {
  if (!failed)
    return (
      <p className="muted" role="status">
        Loading the approval
      </p>
    )
  return (
    <div role="alert">
      <p>Could not load the approval. {words}</p>
      <Button onClick={onRetry}>Try again</Button>
    </div>
  )
}

/** On an earlier request's page, the line that points to the run's newer request, which alone takes a decision now. */
export function NewerRequest({ approvalId }: { approvalId: string }) {
  return (
    <p data-newer-request>
      {NEWER_REQUEST_WORDS} <Link to={`/approvals/${approvalId}`}>Open the newer request</Link>
    </p>
  )
}

export const NEWER_REQUEST_WORDS = 'This run asked again after this request. Only the newer request takes a decision now.'

function LiveRunPage({ run, pinnedApprovalId }: { run: RunView; pinnedApprovalId: string | null }) {
  const fromApproval = pinnedApprovalId !== null
  const { live, restart, tryAgain } = useLiveRun(run.run_id)
  const failed = live.head.phase.state === 'failed'
  const latest = useRun(run.run_id, { poll: failed ? POLL_FAILED_MS : false }).data ?? run
  const useCase = useUseCase(run.use_case_id)
  const [detail, setDetail] = useState<boolean | null>(null)
  useReconnectWhenBehind(failed && live.loaded && latest.last_seq > live.head.seq, restart)

  const ready = live.loaded || live.connection.is === 'live' || live.connection.is === 'settled'
  if (!ready) return <FeedNotReady connection={live.connection} onRetry={tryAgain} />
  if (awaitsFirstAnswer(useCase)) return <Loading />
  return <RunView run={latest} useCase={useCase.data} live={live} fromApproval={fromApproval} pinnedApprovalId={pinnedApprovalId} detail={{ choice: detail, choose: setDetail }} />
}

function useFollowUntilScrolled(newest: number, loadedUpTo: number, list: RefObject<HTMLOListElement | null>): void {
  const following = useRef(true)
  useEffect(() => {
    const stop = () => {
      following.current = false
    }
    const keys = (event: KeyboardEvent) => {
      if (['PageDown', 'PageUp', 'ArrowDown', 'ArrowUp', 'Home', 'End', ' '].includes(event.key)) stop()
    }
    window.addEventListener('wheel', stop, { passive: true })
    window.addEventListener('touchmove', stop, { passive: true })
    window.addEventListener('keydown', keys)
    return () => {
      window.removeEventListener('wheel', stop)
      window.removeEventListener('touchmove', stop)
      window.removeEventListener('keydown', keys)
    }
  }, [])
  useEffect(() => {
    if (!following.current || newest <= loadedUpTo) return
    list.current?.lastElementChild?.scrollIntoView({ block: 'nearest', behavior: motionAllowed() ? 'smooth' : 'auto' })
  }, [newest, loadedUpTo, list])
}

interface RunViewProps {
  readonly run: RunView
  readonly useCase: UseCaseView | undefined
  readonly live: LiveRun
  readonly fromApproval: boolean
  readonly pinnedApprovalId: string | null
  /** Whether a long Step by step is open, once the person chose. Null follows the run. */
  readonly detail: { readonly choice: boolean | null; readonly choose: (open: boolean) => void }
}

function RunView({ run, useCase, live, fromApproval, pinnedApprovalId, detail }: RunViewProps) {
  const { shown, loadedUpTo } = live
  const story = useRunStory(run, live, pinnedApprovalId)
  const errorWords = useErrorWords()
  const { me, nameOf, approval, facts, stations } = story
  const fromChat = useFromChat()
  const [lands] = useState(() => landingOf(shown.phase.state, fromApproval))
  const logList = useRef<HTMLOListElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const n8nAccess = me?.n8n_access === true
  const mayOpenN8n = useMayOpenInN8n(useCase?.live_check?.fix_by === 'n8n_copy' ? run.use_case_id : null, me)
  /** Redrawn each minute, so a fix whose twenty minutes run out stops showing as at work. */
  const now = useNow(() => new Date()).getTime()
  const fixAsk = {
    runId: run.run_id,
    useCaseId: run.use_case_id,
    operator: story.stopped.me?.operator === true,
    next: story.stopped.advice?.answers.next,
    offer: run.state === 'failed' ? run.fix_offer : undefined,
    now,
    approverId: me?.roles.includes('approver') ? me.id : null,
  }
  const fixLeading = useFixLeads({ ...fixAsk, fix: shown.fix })
  const advice = story.stopped.advice
  /** A fix holds the page's one button, so the stop's Retry waits in More. */
  const retryInMore = fixLeading && !(shown.phase.state === 'failed' && shown.phase.reason === 'WriteUnconfirmed') && story.stopped.me?.operator === true && story.stopped.modelOff !== true && stoppedActions(run.run_id, advice?.answers.retry.possible === true)[0]?.kind === 'retry'

  const waiting = shown.phase.state === 'awaiting_approval'
  const saidByMe = me ? shown.chat.findLast((item) => item.kind === 'decided' && item.by === me.id) : undefined
  const [said, setSaid] = useState<ToastMessage | null>(null)
  const say = (text: string) => setSaid((before) => ({ id: (before?.id ?? 0) + 1, text }))
  const place: RunPlace = { focus: () => heading.current?.focus(), say }
  const decision = useDecision(approval, partyOf(approval, me?.id), (recorded) => {
    if (recorded.verdict === 'decline') say(declinedNowWords({ reason: recorded.reason ?? null }))
  })
  const questions = useQuestions(approval, nameOf, say)
  const rows = logRowsOf(shown.chat, nameOf, story.quick)
  const messages = messageRowsOf(shown.chat)
  const open = historyOpen(detail.choice, shown)
  const answered = decision.recorded !== null && !waiting && !WORKING.has(shown.phase.state)
  const focused = useRef(false)
  useEffect(() => {
    if (!answered || focused.current) return
    focused.current = true
    const line = logList.current?.querySelector<HTMLElement>(`[data-gate-said="${saidByMe?.seq ?? ''}"]`)
    ;(open ? line : document.getElementById(DECISION_ID))?.focus({ preventScroll: true })
  })

  const newest = shown.chat.at(-1)
  const next = declinedNext({ test: run.test, watchlist: useCase?.template === 'software_watchlist' }, nextRunOf(useCase), new Date())
  const announce = newest && newest.seq > loadedUpTo ? announcementOf(newest, nameOf, next) : null
  const status = statusOf(facts, nameOf)

  const pageTitle = `${run.use_case_name}: ${status.label}`
  useEffect(() => {
    document.title = `${pageTitle} · ${PRODUCT}`
  }, [pageTitle])

  useEffect(() => {
    if (lands === null) return
    const decisionArea = document.getElementById(DECISION_ID)
    if (!decisionArea) {
      document.querySelector<HTMLElement>('main h1')?.focus({ preventScroll: true })
      return
    }
    decisionArea.focus({ preventScroll: true })
    if (scrollsToDecision(lands, decisionArea.getBoundingClientRect(), window.innerHeight)) decisionArea.scrollIntoView({ block: 'start' })
  }, [lands])

  useFollowUntilScrolled(newest?.seq ?? 0, loadedUpTo, logList)

  const modelFinished = isFinished(shown.phase)
  const found = foundLine(shown.release, run.use_case_name, useCase?.template, new Date())
  const failure = shown.phase.state === 'failed' ? shown.phase : null
  const safeId = `${run.run_id}-safe`
  const troubleFace = troubleFaceOf(facts.state, shown.fix, now)
  const requested = story.approvalId !== null && (holdsARequest(shown.phase.state) || story.newerApprovalId !== null)
  const checked = failure?.reason === 'LiveCheck' ? shown.liveCheck : null
  /** A test run compares with nothing: only live runs say whether the workflow works. */
  const sinceItWorked = run.test ? null : <WhatChanged runId={run.run_id} attempt={shown.chat.filter((item) => item.kind === 'retried').length} />
  const mayDecide = approval !== undefined && approval.card.state === 'waiting' && canDecideNow(approval, decision)
  /** A finished run that read says the main sentence of what it found in its status box, and keeps the list and the rest under it. */
  const ran = modelFinished && shown.phase.state === 'succeeded' ? ranWords(shown, stations) : null
  const leadWords = found ?? ran?.lead ?? null
  const leadInBox = ran !== null && !requested && leadWords !== null
  const base = leadInBox ? withFound(statusWordsOf(facts, nameOf), leadWords) : statusWordsOf(facts, nameOf)
  // A run the live check stopped is headed as Direction B heads it, and the card under it says why (ADR 0081).
  const liveStopWords = checked !== null ? { ...base, heading: STOPPED_BEFORE.replace(/\.$/, ''), line: '' } : base
  const stopWords = failure !== null && checked === null ? stoppedWords(base, advice?.answers.what_happened, failure.message) : liveStopWords
  const words = !fromApproval ? stopWords : story.newerApprovalId !== null ? EARLIER_REQUEST_STATUS : approvalStatusWords(base, mayDecide, (approval?.steps.length ?? 1) > 1)
  const box = (
    <StatusBox {...words}>
      <RunMore runId={run.run_id} useCaseId={run.use_case_id} retry={retryInMore} n8n={n8nAccess && !(checked !== null && opensN8nFor(checked, useCase?.live_check ?? null, mayOpenN8n))} />
    </StatusBox>
  )
  const head = box
  const main = failure && checked ? (
    <DecisionArea label="Why it stopped" head={head}>
      <RunPlaceContext.Provider value={place}>
        <LiveCheckStop runId={run.run_id} useCaseId={run.use_case_id} stop={checked} check={useCase?.live_check ?? null} mayOpenN8n={mayOpenN8n} retryable={failure.retryable} operator={story.stopped.me?.operator === true}>
          {sinceItWorked}
        </LiveCheckStop>
      </RunPlaceContext.Provider>
    </DecisionArea>
  ) : failure && story.newerApprovalId === null ? (
    <DecisionArea label="Why it stopped" head={head}>
      <TroubleCard face={troubleFace}>
        <StopAnswers failure={failure} {...story.stopped} safeId={safeId} named happenedInBox={advice !== undefined} />
        <RunPlaceContext.Provider value={place}>
          <div className={styles['stopActions']}>
            <StopNext runId={run.run_id} useCaseId={run.use_case_id} failure={failure} {...story.stopped} quiet={fixLeading} safeId={safeId} />
          </div>
        </RunPlaceContext.Provider>
        <FixSection {...fixAsk} stopped={failure.message} fix={shown.fix} loadedUpTo={loadedUpTo} />
        {sinceItWorked}
      </TroubleCard>
    </DecisionArea>
  ) : requested ? (
    <DecisionArea label="Approval" head={head}>
      {story.newerApprovalId !== null ? <NewerRequest approvalId={story.newerApprovalId} /> : null}
      {approval ? (
        <RunDecision
          approval={approval}
          found={found}
          decision={decision}
          reasons={story.quick}
          requester={nameOf(approval.requester)}
          questions={questions}
          me={me?.id}
          party={partyOf(approval, me?.id)}
          nameOf={nameOf}
          now={new Date()}
        />
      ) : (
        <ApprovalNotRead failed={story.approvalRead.failed} words={errorWords(story.approvalRead.error)} onRetry={story.approvalRead.retry} />
      )}
      {shown.phase.state === 'rejected' ? <Outcome declinedNext={next} testAgain={testAgainOf({ ...run, state: shown.phase.state }, me, story.stopped.modelOff ?? false)} /> : null}
    </DecisionArea>
  ) : (
    <DecisionArea label="Run" head={head}>
      {found && !leadInBox ? <p>{found}</p> : null}
      {ran ? <Ran words={ran} ending={stageWords(facts, nameOf)} leadInBox={leadInBox && found === null} endingInBox={!leadInBox} /> : null}
    </DecisionArea>
  )
  const asOf = new Date()
  const title = fromApproval ? 'Run approval' : run.use_case_name
  const subLine = fromApproval
    ? askedLine(run.use_case_name, run, approval ? nameOf(approval.requester) : null, asOf)
    : startedLine(run, shown.trigger, shown.startedBy, nameOf, asOf)

  return (
    <div className={styles['page']} data-narrow data-review={fromApproval || undefined}>
      <div className={styles['pagehead']}>
        {fromChat ? null : (
          <Link to={workflowPath(run)} className={styles['back']}>
            <IconChevronLeft size={14} />
            {BACK_TO_WORKFLOW}
          </Link>
        )}
        <div className={styles['head']}>
          <h1 ref={heading} tabIndex={-1} data-page-moves-focus={lands !== null || undefined}>
            {title}
          </h1>
          <RunPill facts={facts} nameOf={nameOf} />
        </div>
        <p className={styles['sub']}>{subLine}</p>
        <p className={styles['status']} role="status">
          {statusWords(live)}
        </p>
      </div>
      <RunBody
        top={main}
        steps={
          <RunSteps
            stations={stations}
            model={shown}
            nameOf={nameOf}
            phase={shown.phase.state}
            plannerTookPart={plannerTookPart(shown)}
            found={found}
            stage={<RunStage stations={stations} phase={shown.phase.state} plannerTookPart={plannerTookPart(shown)} />}
          />
        }
        rest={<History title="Details and history" rows={rows} messages={messages} loadedUpTo={loadedUpTo} open={open} onToggle={detail.choose} listRef={logList} />}
      />
      <div className="visually-hidden" aria-live="polite">
        {announce ?? ''}
      </div>
      <Toast message={said} onDismiss={() => setSaid(null)} />
    </div>
  )
}

/** The page's status line: only what the live connection says, and nothing once the run is over, since the record and the status already say what was decided. */
export function statusWords(live: LiveRun): string {
  if (live.connection.is === 'reconnecting' && !isFinished(live.shown.phase)) return 'Lost the live connection. Trying again.'
  if (live.connection.is === 'closed') return 'Stopped following this run. Reload the page to see what changed.'
  return ''
}
