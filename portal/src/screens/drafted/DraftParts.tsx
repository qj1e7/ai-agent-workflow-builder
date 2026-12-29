import { Canvas } from '../../ui/Canvas'
import { StepCards } from './StepCards'
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { useErrorWords } from '../../api/context'
import { useChangeDrafted, useDiscardDrafted, useDoneInN8n, useDrafted, useDraftedSnapshot, useEditInN8n, useDeployDrafted, useRefine, useSimulateAgain, useStopInN8n } from '../../api/draftedQueries'
import { pressOnce, useLatch, whenAnswered } from '../../api/latch'
import { canChangeSettings } from '../../api/me'
import { useMe, useUseCase } from '../../api/queries'
import type { DraftedWorkflowView, ExplainFlag, SimulationView, UseCaseState } from '../../api/types'
import { Button, ButtonLink } from '../../ui/Button'
import { ActionMenu } from '../../ui/ActionMenu'
import { CardFold } from '../../ui/Card'
import { Link } from '../../ui/Link'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { DraftPill } from '../home/Building'
import { useAskForChange, useBookingTarget, useShowRevision } from '../home/ChatProvider'
import { useAsker } from '../home/asker'
import { approvalStepParts, PUT_IT_BACK, REMOVE_THE_STEP } from '../home/approvalStep'
import { PartsList } from '../home/PartsList'
import { useMainButton } from '../home/primary'
import { Flag, Words } from '../explain/Report'
import { ADD_SYSTEM_PATH } from '../settings/systems'
import { RunLine } from '../run/RunLine'
import { openPendingTab } from '../../ui/newTab'
import { SetN8nPasswordAfter, WithN8nLogin } from '../workflows/N8nLoginHint'
import { leftOutWords } from '../workflows/workflow'
import { workingWords } from '../run/words'
import {
  addedWords,
  CANCELLED_WAITING_WORDS,
  deployLines,
  DISCARD,
  draftedPill,
  draftedTitle,
  DONE,
  EDIT_IN_SANDBOX,
  inN8nWords,
  KEEP_THE_DRAFT,
  NOT_CONNECTED_RISK,
  notConnectedWords,
  revisionWords,
  riskNotes,
  goesAtOnce,
  highRiskWords,
  riskyWords,
  sandboxLine,
  sandboxTryAgain,
  stepLineOf,
  STOP_EDITING,
  sureDiscard,
  SURE_STOP_EDITING,
  YES_DISCARD,
  changesWords,
} from './drafted'
import { checkOf } from './send'
import { ChecksBeforeDeploy } from './ChecksBeforeDeploy'
import { DraftedSettings, unfixedOf, unsavedOf, useAskEdits, type AskEdits } from './DraftedSettings'
import { FIX_THE_NUMBER } from './askNumber'
import { Refinement } from './Refinement'
import { useSend, type Send } from './SendDraft'
import { SimulationResult } from './SimulationResult'
import type { PieceId } from './draftTabs'
import styles from './Drafted.module.css'

const TICK_MS = 1000

export function BookingQuestion({ view, restoreRequest }: { view: DraftedWorkflowView; restoreRequest?: ((draftedId: string) => void) | undefined }) {
  const target = useBookingTarget(view)
  const main = useMainButton()
  const operator = useAsker() === 'operator'
  const active = operator && target !== null
  const edit = operator && main === 'primary' && view.revision === 1 && view.words.trim() ? restoreRequest : null
  const hint = active
    ? 'Reply with the name of the system your team uses.'
    : edit ? 'Edit your request to include the booking system.' : 'The booking system is missing. Nothing was booked.'
  return (
    <>
      <p className={styles['said']}>{view.words}</p>
      <p className={styles['note']} role="status">{hint}</p>
      {edit ? <div className={styles['picks']}><Button variant={main} onClick={() => edit(view.drafted_id)}>Edit request</Button></div> : null}
    </>
  )
}

export function BookingEdit({ id, revision, edit }: { id: string; revision: number; edit: (id: string) => void }) {
  const view = useDraftedSnapshot(id)
  const target = useBookingTarget(view)
  if (!target || target.revision !== revision || revision !== 1 || !view?.words.trim()) return null
  return <div className={styles['picks']}><Button variant="secondary" onClick={() => edit(id)}>Edit request</Button></div>
}

/** Announce each reported stage once. The elapsed time keeps ticking beside it. */
export function Elapsed({ since, stage }: { since: number | null; stage?: string | undefined }) {
  const [shown] = useState(Date.now)
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), TICK_MS)
    return () => clearInterval(timer)
  }, [])
  if (!stage) return <p className={styles['note']} role="status">{workingWords(since ?? shown, now, false)}</p>
  const elapsed = workingWords(since ?? shown, now, true)
  return (
    <p className={styles['note']}>
      <span role="status">{stage}</span>{elapsed === '…' ? elapsed : `, ${elapsed}`}
    </p>
  )
}

export function DraftReadProblem({ query }: { query: Pick<ReturnType<typeof useDrafted>, 'isFetching' | 'refetch'> }) {
  return (
    <>
      <p className={styles['problem']} role="alert">I couldn’t check the draft. Checking again won’t start a new one.</p>
      <div className={styles['actions']}>
        <Button loading={query.isFetching} onClick={() => void query.refetch()}>Check again</Button>
      </div>
    </>
  )
}

export function Head({ view, revision, life }: { view: Pick<DraftedWorkflowView, 'state'> & { in_n8n?: DraftedWorkflowView['in_n8n'] }; revision: number; life?: UseCaseState | undefined }) {
  const pill = draftedPill(view.state, life)
  return (
    <span className={styles['headEnd']}>
      <span className={styles['revision']}>{revisionWords(revision)}</span>
      {pill ? <DraftPill label={pill.label} tone={pill.tone} /> : null}
    </span>
  )
}

/** Where the deploy stands, in the lines `deployLines` gives: the stage, then the approval-off line beside Deploy to live. */
function DeployLines({ view }: { view: DraftedWorkflowView }) {
  return (
    <>
      {deployLines(view).map((line) => (
        <p key={line.words} className={styles[line.tone === 'ok' ? 'ok' : line.tone === 'note' ? 'note' : 'said']} data-deploy>
          {line.words}
        </p>
      ))}
    </>
  )
}

/** The workflow a deploy went live as, once it is on. */
export const liveAs = (view: DraftedWorkflowView): string | null => (view.state === 'deployed' && view.deploy?.state === 'on' ? view.deploy.use_case_id : null)

/**
 * The buttons while the draft is open in the sandbox, for the person who opened it (ADR 0066, amended 13 Dec 2026, point 6): Done is the
 * one button, and it reads the copy back. The link to the editor and Stop editing, last and asking first, sit in More. Anyone else has
 * the words in the status. On the card and on the page of a draft whose test run stopped (W16h A1).
 */
export function InN8nActions({ view, onProblem }: { view: DraftedWorkflowView; onProblem: (words: string | null) => void }) {
  const main = useMainButton()
  const words = useErrorWords()
  const done = useDoneInN8n(view.drafted_id)
  const stop = useStopInN8n(view.drafted_id)
  const latch = useLatch()
  const showRevision = useShowRevision()
  const [confirming, setConfirming] = useState(false)
  const more = useRef<HTMLButtonElement>(null)
  const editor = view.in_n8n?.editor_url ?? null
  if (editor === null) return null
  if (confirming) {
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
  return (
    <>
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
        {DONE}
      </Button>
      <WithN8nLogin key="more">
        <ActionMenu
          label="More"
          buttonRef={more}
          items={[
            { key: 'editor', label: EDIT_IN_SANDBOX, onSelect: () => void window.open(editor, '_blank', 'noopener') },
            { key: 'stop', label: STOP_EDITING, danger: true, onSelect: () => setConfirming(true) },
          ]}
        />
      </WithN8nLogin>
    </>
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

/** Opens the newest revision's copy in the sandbox n8n, in a new tab: on the card, and on the page of a draft whose test run stopped (W16h A1). */
export function EditInN8n({ view, onProblem }: { view: DraftedWorkflowView; onProblem: (words: string | null) => void }) {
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

export function Foot({ view, send, onProblem }: { view: DraftedWorkflowView; send: Send; onProblem: (words: string | null) => void }) {
  const askForChange = useAskForChange()
  const open = liveAs(view)
  const actions: ReactNode[] = []
  const inN8n = view.state === 'draft' && view.in_n8n !== null
  const more = useRef<HTMLButtonElement>(null)
  if (inN8n) {
    actions.push(<InN8nActions key="in-n8n" view={view} onProblem={onProblem} />)
  } else {
    if (view.state === 'draft') {
      // The one button is Change when practice found nothing to fix it with, so a second one isn't drawn.
      if (askForChange && !send.changeIsButton) {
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
    }
    // One press. It tries the version on practice copies first when it hasn't been tried, then asks an Approver, or deploys when nobody has to approve it. The platform says why it can't, with the sandbox's hold after every other reason (ADR 0058, ADR 0061, ADR 0066).
    actions.push(
      view.can_deploy ? (
        <Fragment key="send">{send.button}</Fragment>
      ) : view.state === 'draft' && sandboxTryAgain(view) ? (
        <SandboxTryAgain key="sandbox-again" draftedId={view.drafted_id} />
      ) : view.state === 'draft' && view.why_not_deploy ? (
        <span key="why" className={styles['stand']}>
          {view.why_not_deploy}
        </span>
      ) : null,
    )
    // Send anyway skips only the practice result, so it stays out while the platform refuses a send for another reason (ADR 0066, amended 13 Dec 2026, point 3).
    if (send.anyway && view.can_deploy) actions.push(<ActionMenu key="more" label="More" items={[send.anyway]} buttonRef={more} />)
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

/** Whether the foot shows a Deploy to live button, as the buttons there decide. The words about what it does stand only with it. */
export const deployShown = (view: DraftedWorkflowView): boolean => view.can_deploy && view.in_n8n === null

/** The newest revision tried on practice copies. The draft's one button tries it again, so the result has none of its own. */
function DraftedSimulation({ simulation, deploy }: { simulation: SimulationView; deploy: boolean }) {
  return <SimulationResult simulation={simulation} closing={deploy ? 'deploy' : 'none'} fold />
}

/**
 * One Approval step row for each write, from the platform's own account of the layout. Remove the step and Put it back ask for the
 * change in words, as a typed change does, so a new revision comes back for the Approver to read. They show only where the card
 * already lets this person ask for a change (principle 9).
 */
function ApprovalSteps({ view, onProblem }: { view: DraftedWorkflowView; onProblem: (words: string | null) => void }) {
  const askForChange = useAskForChange()
  const showRevision = useShowRevision()
  const change = useChangeDrafted()
  const latch = useLatch()
  const words = useErrorWords()
  if (view.approval_steps.length === 0) return null
  const may = view.state === 'draft' && view.in_n8n === null && askForChange !== null
  const ask = (said: string) =>
    pressOnce<DraftedWorkflowView>(latch, (outcome) => whenAnswered(change.mutateAsync({ draftedId: view.drafted_id, words: said, revision: view.revision }), outcome), {
      onSuccess: (next) => {
        onProblem(null)
        showRevision?.(next.drafted_id, next.card_revision)
      },
      onError: (error) => onProblem(words(error)),
    })
  const rows = view.approval_steps.map((step, index) => ({
    key: String(index),
    kept: step.kept,
    words: step.words,
    fromWords: step.from_words,
    action: may ? (
      <button
        type="button"
        className={styles['linkButton']}
        disabled={change.isPending}
        onClick={() => ask(step.kept ? `Remove the approval step before “${step.write}”.` : `Put the approval step back before “${step.write}”.`)}
      >
        {step.kept ? REMOVE_THE_STEP : PUT_IT_BACK}
        <span className="visually-hidden"> before “{step.write}”</span>
      </button>
    ) : null,
  }))
  return <PartsList parts={approvalStepParts(rows)} short label="Approval steps" />
}

/** How the draft was built: detail, so it waits under one fold, closed (principle 2). Nothing when there is nothing to say. */
function BuiltHow({ sandbox, added }: { readonly sandbox: string | null; readonly added: string | null }) {
  if (sandbox === null && added === null) return null
  return (
    <CardFold summary="How it was built">
      {sandbox ? (
        <p className={styles['note']} data-sandbox>
          {sandbox}
        </p>
      ) : null}
      {added ? <p className={styles['note']}>{added}</p> : null}
    </CardFold>
  )
}

/** How many things look risky, from the one count the platform sends, with the report's risk notes under See them. A risk note never stops it. */
function RiskNotes({ view }: { view: DraftedWorkflowView }) {
  const report = view.report
  const notes = report ? riskNotes(report.flags) : []
  const warning = report ? notConnectedWords(report.touches) : null
  // Its deploy line says what makes it high risk, so it never reads that nothing looks risky (ADR 0070).
  // No risk notes says only that: what it can still change, and what practice showed, sit beside it, so it never reads as a passed test (F34).
  if (view.risky === 0)
    return report && highRiskWords(view.needs) === null ? (
      <p className={styles['said']}>{[riskyWords(0), changesWords(report.touches), checkOf(view.simulation)?.line].filter(Boolean).join(' ')}</p>
    ) : null
  if (notes.length === 0 && warning === null) return <p className={styles['said']}>{riskyWords(view.risky)}</p>
  return (
    <CardFold summary={`${riskyWords(view.risky)} ${view.risky === 1 ? 'See it' : 'See them'}`}>
      <ul className={styles['rows']}>
        {warning !== null ? (
          <li>
            <b>{NOT_CONNECTED_RISK}</b> <span className={styles['note']}>{warning}</span>
          </li>
        ) : null}
        {notes.map((flag, index) => (
          <FlagRow key={index} flag={flag} />
        ))}
      </ul>
    </CardFold>
  )
}

/** A stop the Operator can clear in the app is the one way out the card offers. The others are said once, by why it can't deploy. */
function WayOut({ view }: { view: DraftedWorkflowView }) {
  const stops = (view.report?.flags ?? []).filter((flag) => flag.rule === 'no_platform_key')
  if (stops.length === 0 || view.state !== 'draft') return null
  return (
    <ul className={styles['rows']}>
      {stops.map((flag, index) => (
        <FlagRow key={index} flag={flag} />
      ))}
    </ul>
  )
}

/**
 * A stop for a key the platform doesn't hold has one way out for an Admin, who changes Settings (ADR 0069): add the system. Not for a
 * system the platform can't add, whose stop nobody clears in the app, so the card never points to a dead end (principle 5).
 */
function FlagRow({ flag }: { flag: ExplainFlag }) {
  const admin = canChangeSettings(useMe().data)
  return (
    <Flag flag={flag}>
      {flag.rule === 'no_platform_key' && flag.clears === 'needs_a_setting' && admin ? (
        <Link className={styles['linkButton']} to={ADD_SYSTEM_PATH}>
          Add it in Settings, Systems
        </Link>
      ) : null}
    </Flag>
  )
}

/** What a revision's pieces and its one button share: the settings the person is editing, the button's state, and the problem line. */
export interface DraftWork {
  readonly ask: AskEdits
  readonly send: Send
  readonly life: UseCaseState | undefined
  /** The line about what went wrong, from a press here or in the button. */
  readonly problem: string | null
  readonly setProblem: (words: string | null) => void
}

/** Where the workflow this draft went live as stands now, so its pill says paused or turned off. */
export function useLife(view: DraftedWorkflowView): UseCaseState | undefined {
  const liveId = liveAs(view)
  return useUseCase(liveId ?? '', liveId !== null).data?.state
}

export function useDraftWork(view: DraftedWorkflowView): DraftWork {
  const [problem, setProblem] = useState<string | null>(null)
  const main = useMainButton()
  const query = useDrafted(view.drafted_id)
  const simulate = useSimulateAgain(view.drafted_id)
  const deploy = useDeployDrafted(view.drafted_id)
  const refine = useRefine(view.drafted_id)
  const askForChange = useAskForChange()
  const offered = view.refinement?.state === 'offered' && view.refinement.can_start
  const ask = useAskEdits()
  const unfixed = view.state === 'draft' && unfixedOf(view, ask.edits)
  const send = useSend({
    // A number that isn't one holds the button, and so does one still on its way to the platform, which would send the old number.
    ...(unfixed ? { fixFirst: FIX_THE_NUMBER } : {}),
    disabled: view.state === 'draft' && !unfixed && unsavedOf(view, ask.edits),
    simulation: view.simulation,
    atOnce: goesAtOnce(view),
    start: view.simulation?.can_try_again ? () => simulate.mutateAsync(view.revision) : null,
    read: () => query.refetch().then((read) => read.data?.simulation),
    deploy: () => deploy.mutateAsync({ revision: view.revision }),
    fix: offered ? () => refine.mutateAsync(view.revision) : null,
    change: askForChange
      ? () => {
          askForChange({ draftedId: view.drafted_id, name: view.name ?? 'the workflow', revision: view.revision })
          setTimeout(() => document.getElementById('planner-box')?.focus(), 0)
        }
      : null,
    variant: main,
  })
  const life = useLife(view)
  return { ask, send, life, problem: problem ?? send.problem, setProblem }
}

/** The status at the left of a revision's foot: where the draft is open in n8n, else the one line of its button. */
export const statusOf = (view: DraftedWorkflowView, work: DraftWork): ReactNode => inN8nWords(view) ?? (work.send.line !== null ? <span role="status">{work.send.line}</span> : undefined)

/** Each piece of a revision, or null when it has nothing to say. The card and the pane both lay these out, in their own order. */
export function piecesOf(view: DraftedWorkflowView, work: DraftWork, where: 'card' | 'pane' = 'card'): Record<PieceId, ReactNode> {
  const report = view.report
  const { stations, unjoined } = stepLineOf(view.blocks)
  const sandbox = sandboxLine(view)
  const added = report ? addedWords(report.fixed.length) : null
  return {
    runLine: stations.length === 0 ? null : where === 'pane' ? <StepCards view={view} /> : <RunLine stations={stations} unjoined={unjoined} arrivedLive={null} settled={null} small noRun wraps />,
    // The real blocks, under the step cards and closed: Direction B's plain disclosure (details summary).
    canvas:
      view.blocks.length > 0 ? (
        <details className={styles['blocks']}>
          <summary>The blocks in n8n</summary>
          <Canvas blocks={view.blocks} name={draftedTitle(view)} />
        </details>
      ) : null,
    inShort: report ? (
      <p className={styles['said']} data-in-short>
        <Words segments={report.in_short} />
      </p>
    ) : null,
    builtHow: <BuiltHow sandbox={sandbox?.refused ? null : (sandbox?.words ?? null)} added={added} />,
    setForYou: (
      <>
        {(report?.set_for_you ?? []).map((said, index) => (
          <p key={index} className={styles['note']} data-set-for-you>
            <Words segments={said} />
          </p>
        ))}
      </>
    ),
    keysNotChecked:
      report && report.keys_not_checked.length > 0 ? (
        <p className={styles['note']} data-keys-not-checked>
          <Words segments={report.keys_not_checked} />
        </p>
      ) : null,
    deployLines: <DeployLines view={view} />,
    n8nNotes:
      view.state === 'draft' && view.notes.length > 0 ? (
        <ul className={styles['notes']} data-n8n-notes>
          {view.notes.map((note) => (
            <li key={note} className={styles['note']}>
              {note}
            </li>
          ))}
        </ul>
      ) : null,
    settings: <DraftedSettings view={view} ask={work.ask} />,
    wayOut: <WayOut view={view} />,
    cancelledWaiting: view.replaced_waiting ? <p className={styles['note']}>{CANCELLED_WAITING_WORDS}</p> : null,
    riskNotes: <RiskNotes view={view} />,
    approvalSteps: <ApprovalSteps view={view} onProblem={work.setProblem} />,
    sandboxRefused: sandbox?.refused ? (
      <p className={styles['said']} data-sandbox>
        {sandbox.words}
      </p>
    ) : null,
    checksBeforeDeploy: <ChecksBeforeDeploy view={view} />,
    simulation: view.simulation ? <DraftedSimulation simulation={view.simulation} deploy={deployShown(view)} /> : null,
    refinement: view.refinement ? <Refinement view={view} refinement={view.refinement} fixIsButton={work.send.fixIsButton} /> : null,
  }
}

/**
 * Said first when the drafter couldn't make the change this revision was asked for. The revision is then the draft as it was, so it
 * keeps every way forward, and nothing reads as if the change was made (principle 7).
 */
export function NotChangedLine({ view }: { view: Pick<DraftedWorkflowView, 'not_changed'> }) {
  return view.not_changed ? (
    <p className={styles['problem']} role="status" data-not-changed>
      {view.not_changed}
    </p>
  ) : null
}

/**
 * The parts of the request the Planner crossed before the drafter read it, in the person's own words (C09), as the workflow's own page
 * says them once it is deployed. The draft keeps them, so a part it can't do never reads as part of the draft once the chat is gone.
 */
export const draftLeftOut = ({ left_out: leftOut = [], state }: Pick<DraftedWorkflowView, 'left_out' | 'state'>): string | null =>
  leftOutWords({ left_out: leftOut, agents: [], instruction: '', state: state === 'deployed' ? 'on' : 'draft' })

export function LeftOutLine({ view }: { view: Pick<DraftedWorkflowView, 'left_out' | 'state'> }) {
  const words = draftLeftOut(view)
  return words ? (
    <p className={styles['note']} data-left-out>
      {words}
    </p>
  ) : null
}

/** The line about what went wrong, under a revision's pieces and above its foot. */
export function ProblemLine({ work }: { work: DraftWork }) {
  return work.problem ? (
    <p className={styles['problem']} role="alert">
      {work.problem}
      <SetN8nPasswordAfter problem={work.problem} />
    </p>
  ) : null
}
