import { useContext, useEffect, useState, type ReactNode } from 'react'
import { useErrorWords } from '../../api/context'
import { useDiscardDrafted, useDoneInN8n, useDrafted, useEditInN8n, useSendDrafted, useSetUpAgain, useSimulateAgain, useStopInN8n } from '../../api/draftedQueries'
import { pressOnce, useLatch, whenAnswered } from '../../api/latch'
import { useUseCase } from '../../api/queries'
import type { DraftedWorkflowView, SimulationView, UseCaseState } from '../../api/types'
import { useHoldTurnOn, useSetUp } from '../../api/workflowQueries'
import { Button, ButtonAnchor, ButtonLink } from '../../ui/Button'
import { Card, CardFold } from '../../ui/Card'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { AskTheTeam } from '../home/AskTheTeam'
import { Building, DraftPill } from '../home/Building'
import { useAskForChange, useShowRevision } from '../home/ChatProvider'
import { offerLabel } from '../home/answers'
import { useAsker } from '../home/asker'
import { AskPlanner, useMainButton } from '../home/primary'
import { Flag, Words } from '../explain/Report'
import { RunLine } from '../run/RunLine'
import { openPendingTab } from '../../ui/newTab'
import { WithN8nLogin } from '../workflows/N8nLoginHint'
import { workingWords } from '../run/words'
import {
  addedWords,
  approvedWords,
  CANCELLED_WAITING_WORDS,
  checkedOnceWords,
  declinedWords,
  DISCARD,
  DISCARDED_WORDS,
  draftedPill,
  draftedTitle,
  flagsWords,
  notDraftedWords,
  DONE_IN_SANDBOX,
  EDIT_IN_SANDBOX,
  inN8nWords,
  KEEP_THE_DRAFT,
  ONE_TIME_CHECK,
  revisionWords,
  sandboxLine,
  sandboxTryAgain,
  setUpLine,
  settledWords,
  stationsOf,
  STOP_EDITING,
  sureDiscard,
  SURE_STOP_EDITING,
  TURN_ON_NOW,
  WAITING_FOR_CHECK,
  YES_DISCARD,
} from './drafted'
import { DraftedSettings } from './DraftedSettings'
import { Refinement } from './Refinement'
import { SimulationResult } from './SimulationResult'
import styles from './Drafted.module.css'

const TICK_MS = 1000

/**
 * Time going, from `since` in milliseconds since the epoch, or from when the card first showed when nothing earlier is known. It says
 * nothing else, since only the platform knows what the drafter is doing.
 */
function Elapsed({ since }: { since: number | null }) {
  const [shown] = useState(Date.now)
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), TICK_MS)
    return () => clearInterval(timer)
  }, [])
  return (
    <p className={styles['note']} role="status">
      {workingWords(since ?? shown, now, false)}
    </p>
  )
}

function Head({ view, revision, life }: { view: Pick<DraftedWorkflowView, 'state'> & { in_n8n?: DraftedWorkflowView['in_n8n'] }; revision: number; life?: UseCaseState | undefined }) {
  const pill = draftedPill(view.state, view.in_n8n != null, life)
  return (
    <span className={styles['headEnd']}>
      <span className={styles['revision']}>{revisionWords(revision)}</span>
      {pill ? <DraftPill label={pill.label} tone={pill.tone} /> : null}
    </span>
  )
}

/** The workflow an approved revision was set up as, once n8n holds it, or null. */
const setUpAs = (view: DraftedWorkflowView): string | null => (view.state === 'approved' && view.set_up?.state === 'set_up' ? view.set_up.use_case_id : null)

/** Turn on works as on any set-up card once the platform says the workflow it was set up as is a Draft: never while unread or gone. */
const turnsOnNow = (view: DraftedWorkflowView, life: UseCaseState | undefined): boolean => setUpAs(view) !== null && life === 'draft'

/** The one-time check, one line on the card (ADR 0053, item 3): that it comes before the first run, then who gave it. */
function CheckLine({ view }: { view: DraftedWorkflowView }) {
  if (view.state !== 'approved') {
    return (
      <p className={styles['said']} data-check>
        {ONE_TIME_CHECK}
      </p>
    )
  }
  const by = view.approval?.decided_by ?? null
  return (
    <p className={styles['ok']} data-check>
      {by === null ? approvedWords(view.approval) : checkedOnceWords(by)}
    </p>
  )
}

/** Where an approved set-up stands. A set-up refused or given up leaves a draft, which says why. Once set up, Turn on is next. */
function SetUpLines({ view, life }: { view: DraftedWorkflowView; life?: UseCaseState | undefined }) {
  const words = useErrorWords()
  const again = useSetUpAgain(view.drafted_id)
  const latch = useLatch()
  const [problem, setProblem] = useState<string | null>(null)
  if (view.set_up === null) return null
  const line = setUpLine(view.set_up)
  if (line.kind === 'set_up') return turnsOnNow(view, life) ? <p className={styles['said']}>{TURN_ON_NOW}</p> : null
  return (
    <>
      <p className={styles['said']}>{line.words}</p>
      {line.kind === 'failed' ? (
        <p>
          <Button loading={again.isPending} onClick={() => pressOnce(latch, (outcome) => again.mutate(undefined, outcome), { onError: (error) => setProblem(words(error)) })}>
            Try again
          </Button>
        </p>
      ) : null}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </>
  )
}

/** The buttons while the draft is open in the sandbox: for the person who opened it, a link to its editor, Done in the sandbox and, last, Stop editing, the way out when Done can't read it back. Anyone else has the words in the status. */
function InN8nActions({ view, onProblem }: { view: DraftedWorkflowView; onProblem: (words: string | null) => void }) {
  const main = useMainButton()
  const words = useErrorWords()
  const done = useDoneInN8n(view.drafted_id)
  const latch = useLatch()
  const showRevision = useShowRevision()
  const editor = view.in_n8n?.editor_url ?? null
  if (editor === null) return null
  return (
    <>
      <WithN8nLogin key="open-n8n">
        <ButtonAnchor href={editor}>{EDIT_IN_SANDBOX}</ButtonAnchor>
      </WithN8nLogin>
      <Button
        key="done"
        variant={main}
        loading={done.isPending}
        onClick={() =>
          pressOnce<DraftedWorkflowView>(latch, (outcome) => whenAnswered(done.mutateAsync(), outcome), {
            onSuccess: (next) => {
              onProblem(null)
              showRevision?.(next.drafted_id, next.card_revision)
            },
            onError: (error) => onProblem(words(error)),
          })
        }
      >
        {DONE_IN_SANDBOX}
      </Button>
      <StopEditing key="stop" view={view} onProblem={onProblem} />
    </>
  )
}

/** Stop editing asks first, since what was changed in the sandbox isn't kept. */
function StopEditing({ view, onProblem }: { view: DraftedWorkflowView; onProblem: (words: string | null) => void }) {
  const [confirming, setConfirming] = useState(false)
  const words = useErrorWords()
  const stop = useStopInN8n(view.drafted_id)
  const latch = useLatch()
  if (!confirming) return <Button onClick={() => setConfirming(true)}>{STOP_EDITING}</Button>
  return (
    <ConfirmLine
      groupName={STOP_EDITING}
      question={SURE_STOP_EDITING}
      keep="Keep editing"
      yes="Yes, stop editing"
      busy={stop.isPending}
      onKeep={() => setConfirming(false)}
      onYes={() =>
        pressOnce<DraftedWorkflowView>(latch, (outcome) => whenAnswered(stop.mutateAsync(), outcome), {
          onSuccess: () => onProblem(null),
          onError: (error) => {
            setConfirming(false)
            onProblem(words(error))
          },
        })
      }
    />
  )
}

/** Discard, last among the card's buttons, asks first: an approval still waiting is withdrawn, and the draft can't be got back. */
function DiscardDrafted({ view, onProblem }: { view: DraftedWorkflowView; onProblem: (words: string | null) => void }) {
  const [confirming, setConfirming] = useState(false)
  const words = useErrorWords()
  const discard = useDiscardDrafted(view.drafted_id)
  const latch = useLatch()
  if (!confirming) return <Button onClick={() => setConfirming(true)}>{DISCARD}</Button>
  return (
    <ConfirmLine
      groupName={DISCARD}
      question={sureDiscard(view)}
      keep={KEEP_THE_DRAFT}
      yes={YES_DISCARD}
      busy={discard.isPending}
      onKeep={() => setConfirming(false)}
      onYes={() =>
        pressOnce<DraftedWorkflowView>(latch, (outcome) => discard.mutate(undefined, outcome), {
          onSuccess: () => onProblem(null),
          onError: (error) => {
            setConfirming(false)
            onProblem(words(error))
          },
        })
      }
    />
  )
}

function EditInN8n({ view, onProblem }: { view: DraftedWorkflowView; onProblem: (words: string | null) => void }) {
  const words = useErrorWords()
  const edit = useEditInN8n(view.drafted_id)
  const latch = useLatch()
  return (
    <Button
      key="edit-n8n"
      loading={edit.isPending}
      onClick={() => {
        const tab = openPendingTab()
        pressOnce<DraftedWorkflowView>(latch, (outcome) => whenAnswered(edit.mutateAsync(view.revision), outcome), {
          onSuccess: (next) => {
            onProblem(null)
            if (next.in_n8n?.editor_url) tab.go(next.in_n8n.editor_url)
            else tab.close()
          },
          onError: (error) => {
            tab.close()
            onProblem(words(error))
          },
        })
      }}
    >
      {EDIT_IN_SANDBOX}
    </Button>
  )
}

/** The sandbox did not answer: reading the draft again asks it again (ADR 0058, decision 2). */
function SandboxTryAgain({ draftedId }: { draftedId: string }) {
  const query = useDrafted(draftedId)
  return (
    <Button loading={query.isFetching} onClick={() => void query.refetch()}>
      Try again
    </Button>
  )
}

function Foot({ view, life, onProblem }: { view: DraftedWorkflowView; life: UseCaseState | undefined; onProblem: (words: string | null) => void }) {
  const main = useMainButton()
  const words = useErrorWords()
  const send = useSendDrafted(view.drafted_id)
  const holdTurnOn = useHoldTurnOn()
  const latch = useLatch()
  const askForChange = useAskForChange()
  const open = setUpAs(view)
  const actions: ReactNode[] = []
  const inN8n = view.state === 'draft' && view.in_n8n !== null
  if (inN8n) {
    actions.push(<InN8nActions key="in-n8n" view={view} onProblem={onProblem} />)
  } else if (view.state === 'draft') {
    if (askForChange) {
      actions.push(
        <Button
          key="change"
          onClick={() => {
            askForChange({ draftedId: view.drafted_id, name: view.name ?? 'the workflow', revision: view.revision })
            setTimeout(() => document.getElementById('planner-box')?.focus(), 0)
          }}
        >
          Ask for a change
        </Button>,
      )
    }
    if (view.can_edit_in_n8n) actions.push(<EditInN8n key="edit" view={view} onProblem={onProblem} />)
    // Before the one-time check, Turn on sends the revision for its set-up approval (ADR 0051). The platform says why it can't, with the sandbox's hold after every other reason (ADR 0058, amended 3 Dec 2026).
    actions.push(
      view.can_send ? (
        <Button
          key="send"
          variant={main}
          loading={send.isPending}
          onClick={() => pressOnce(latch, (outcome) => send.mutate(view.revision, outcome), { onSuccess: () => onProblem(null), onError: (error) => onProblem(words(error)) })}
        >
          Turn on
        </Button>
      ) : sandboxTryAgain(view) ? (
        <SandboxTryAgain key="sandbox-again" draftedId={view.drafted_id} />
      ) : view.why_not_send ? (
        <span key="why" className={styles['stand']}>
          {view.why_not_send}
        </span>
      ) : null,
    )
  }
  const setUpId = setUpAs(view)
  if (setUpId !== null && turnsOnNow(view, life)) {
    actions.push(
      <Button key="turn-on" variant={main} onClick={() => holdTurnOn(setUpId)}>
        Turn on
      </Button>,
    )
  }
  if (open !== null) {
    actions.push(
      <ButtonLink key="open" to={`/workflows/${encodeURIComponent(open)}`}>
        Open it
      </ButtonLink>,
    )
  }
  if (view.can_discard) actions.push(<DiscardDrafted key="discard" view={view} onProblem={onProblem} />)
  return <>{actions}</>
}

/** Whether the foot shows a Turn on button, as the buttons there decide. The words about what Turn on does stand only with it. */
function turnOnShown(view: DraftedWorkflowView, life: UseCaseState | undefined): boolean {
  return (view.state === 'draft' && view.in_n8n === null && view.can_send) || turnsOnNow(view, life)
}

/** The newest revision tried on practice systems. Try again asks for this revision, so a newer one is never tried by it. */
function DraftedSimulation({ view, simulation, turnOn }: { view: DraftedWorkflowView; simulation: SimulationView; turnOn: boolean }) {
  const again = useSimulateAgain(view.drafted_id)
  return <SimulationResult simulation={simulation} {...(turnOn ? {} : { closing: 'none' as const })} fold tryAgain={{ pending: again.isPending, press: (outcome) => again.mutate(view.revision, outcome) }} />
}

/** A revision that has been read: the step line, In short, what was added, the flags, and where it stands. */
function Revision({ view }: { view: DraftedWorkflowView }) {
  const [problem, setProblem] = useState<string | null>(null)
  const setUpId = setUpAs(view)
  const life = useUseCase(setUpId ?? '', setUpId !== null).data?.state
  const pressed = useSetUp(setUpId ?? '') !== undefined
  if (setUpId !== null && pressed) return <Building useCaseId={setUpId} title={draftedTitle(view)} parts={[]} newAgents={[]} draftKept={false} />
  const report = view.report
  const stations = stationsOf(view.blocks)
  const sandbox = sandboxLine(view)
  const added = report ? addedWords(report.fixed.length) : null
  return (
    <Card
      title={draftedTitle(view)}
      pill={<Head view={view} revision={view.revision} life={life} />}
      status={inN8nWords(view) ?? undefined}
      actions={<Foot view={view} life={life} onProblem={setProblem} />}
    >
      {stations.length > 0 ? <RunLine stations={stations} arrivedLive={null} settled={null} small noRun /> : null}
      {report ? (
        <p className={styles['said']} data-in-short>
          <Words segments={report.in_short} />
        </p>
      ) : null}
      {view.simulation ? <DraftedSimulation view={view} simulation={view.simulation} turnOn={turnOnShown(view, life)} /> : null}
      {sandbox ? (
        <p className={sandbox.refused ? styles['said'] : styles['note']} data-sandbox>
          {sandbox.words}
        </p>
      ) : null}
      {view.refinement ? <Refinement view={view} refinement={view.refinement} /> : null}
      {added ? <p className={styles['note']}>{added}</p> : null}
      {view.flags > 0 ? (
        report && report.flags.length > 0 ? (
          <CardFold summary={`${flagsWords(view.flags)} ${view.flags === 1 ? 'See it' : 'See them'}`}>
            <ul className={styles['rows']}>
              {report.flags.map((flag, index) => (
                <Flag key={index} flag={flag} />
              ))}
            </ul>
          </CardFold>
        ) : (
          <p className={styles['said']}>{flagsWords(view.flags)}</p>
        )
      ) : null}
      <CheckLine view={view} />
      {view.replaced_waiting ? <p className={styles['note']}>{CANCELLED_WAITING_WORDS}</p> : null}
      {view.state === 'waiting' ? <p className={styles['note']}>{WAITING_FOR_CHECK}</p> : null}
      {view.state === 'approved' ? <SetUpLines view={view} life={life} /> : null}
      {view.state === 'draft' && view.set_up !== null ? <SetUpLines view={view} /> : null}
      {view.state === 'draft' && view.notes.length > 0 ? (
        <ul className={styles['notes']} data-n8n-notes>
          {view.notes.map((note) => (
            <li key={note} className={styles['note']}>
              {note}
            </li>
          ))}
        </ul>
      ) : null}
      <DraftedSettings view={view} />
      {view.state === 'declined' ? <p className={styles['said']}>{declinedWords(view.approval)}</p> : null}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </Card>
  )
}

/**
 * A draft the drafter couldn't make: the heading says so, the words say why once, and the task it could draft instead is a button
 * that asks the Planner for it, as a free reply's offer does. Only an Operator in the chat gets it: an Approver's words never start
 * a draft (ADR 0057), and outside the chat nothing could send it.
 */
function NotDrafted({ view, revision }: { view: DraftedWorkflowView; revision: number }) {
  const main = useMainButton()
  const ask = useContext(AskPlanner)
  const operator = useAsker() === 'operator'
  const said = view.said ?? 'I couldn’t draft that.'
  const why = notDraftedWords(said)
  const instead = view.instead && ask && operator ? view.instead : null
  return (
    <Card title={draftedTitle(view)} pill={<Head view={view} revision={revision} />} foot={<AskTheTeam capability="Draft an n8n workflow" starter={`I asked the Planner for: ${view.words}\n\n${said}`} />}>
      {why ? <p className={styles['said']}>{why}</p> : null}
      {instead ? (
        <div className={styles['picks']}>
          <Button variant={main} onClick={() => ask?.(instead)}>
            {offerLabel(instead)}
          </Button>
        </div>
      ) : null}
    </Card>
  )
}

/**
 * The drafted workflow's card, from the platform's own account of it (ADR 0051). Each card knows its revision: once a newer one
 * exists, an older card settles into one line, so only the newest asks anything. `pressed` is when the person sent the words the
 * Planner started it from, so its working time counts the Planner's own time too.
 */
export function DraftedCard({ draftedId, revision, pressed = null }: { draftedId: string; revision: number; pressed?: number | null }) {
  const query = useDrafted(draftedId)
  const view = query.data
  if (view === undefined) {
    return (
      <Card title="Drafting it as an n8n workflow" pill={<Head view={{ state: 'drafting' }} revision={revision} />}>
        {query.isError ? (
          <p className={styles['problem']} role="alert">
            I couldn’t read the draft. <Button onClick={() => void query.refetch()}>Try again</Button>
          </p>
        ) : (
          <Elapsed since={pressed} />
        )}
      </Card>
    )
  }
  if (revision < view.card_revision) {
    return (
      <Card title={draftedTitle(view)}>
        <p className={styles['note']}>{settledWords(revision, view.card_revision)}</p>
      </Card>
    )
  }
  if (view.state === 'discarded') {
    return (
      <Card title={draftedTitle(view)} pill={<Head view={view} revision={view.revision} />}>
        <p className={styles['note']}>{DISCARDED_WORDS}</p>
      </Card>
    )
  }
  if (view.state === 'drafting' || revision > view.revision) {
    return (
      <Card title={draftedTitle(view)} pill={<Head view={{ state: 'drafting' }} revision={revision} />}>
        <Elapsed since={pressed ?? (view.state === 'drafting' ? Date.parse(view.started_at) : null)} />
      </Card>
    )
  }
  if (view.state === 'not_drafted') return <NotDrafted view={view} revision={revision} />
  return <Revision view={view} />
}
