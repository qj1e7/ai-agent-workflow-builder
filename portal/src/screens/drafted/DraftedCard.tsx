import { Fragment, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useErrorWords } from '../../api/context'
import { useChangeDrafted, useDiscardDrafted, useDoneInN8n, useDrafted, useEditInN8n, useDeployDrafted, useRefine, useSimulateAgain, useStopInN8n } from '../../api/draftedQueries'
import { pressOnce, useLatch, whenAnswered } from '../../api/latch'
import { canChangeSettings } from '../../api/me'
import { useMe, useUseCase } from '../../api/queries'
import type { DraftedWorkflowView, ExplainFlag, SimulationView, UseCaseState } from '../../api/types'
import { Button, ButtonLink } from '../../ui/Button'
import { ActionMenu } from '../../ui/ActionMenu'
import { Card, CardFold } from '../../ui/Card'
import { Link } from '../../ui/Link'
import { ConfirmLine } from '../../ui/ConfirmLine'
import { AskTheTeam } from '../home/AskTheTeam'
import { DraftPill } from '../home/Building'
import { useAskForChange, useShowRevision } from '../home/ChatProvider'
import { offerLabel } from '../home/answers'
import { useAsker } from '../home/asker'
import { approvalStepParts, PUT_IT_BACK, REMOVE_THE_STEP } from '../home/approvalStep'
import { PartsList } from '../home/PartsList'
import { AskPlanner, useMainButton } from '../home/primary'
import { Flag, Words } from '../explain/Report'
import { ADD_SYSTEM_PATH } from '../settings/systems'
import { RunLine } from '../run/RunLine'
import { openPendingTab } from '../../ui/newTab'
import { WithN8nLogin } from '../workflows/N8nLoginHint'
import { workingWords } from '../run/words'
import {
  addedWords,
  CANCELLED_WAITING_WORDS,
  deployLines,
  DISCARD,
  DISCARDED_WORDS,
  draftedPill,
  draftedTitle,
  notDraftedWords,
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
  settledWords,
  stepLineOf,
  STOP_EDITING,
  sureDiscard,
  SURE_STOP_EDITING,
  YES_DISCARD,
} from './drafted'
import { ChecksBeforeDeploy } from './ChecksBeforeDeploy'
import { DraftedSettings, unfixedOf, unsavedOf, useAskEdits } from './DraftedSettings'
import { FIX_THE_NUMBER } from './askNumber'
import { Refinement } from './Refinement'
import { useSend, type Send } from './SendDraft'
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
const liveAs = (view: DraftedWorkflowView): string | null => (view.state === 'deployed' && view.deploy?.state === 'on' ? view.deploy.use_case_id : null)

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

function Foot({ view, send, onProblem }: { view: DraftedWorkflowView; send: Send; onProblem: (words: string | null) => void }) {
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
const deployShown = (view: DraftedWorkflowView): boolean => view.can_deploy && view.in_n8n === null

/** The newest revision tried on practice copies. The draft's one button tries it again, so the result has none of its own. */
function DraftedSimulation({ simulation, deploy }: { simulation: SimulationView; deploy: boolean }) {
  return <SimulationResult simulation={simulation} closing={deploy ? 'deploy' : 'none'} fold />
}

/** A revision that has been read: the step line, In short, what was added, the flags, and where it stands. */
function Revision({ view }: { view: DraftedWorkflowView }) {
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
  const liveId = liveAs(view)
  const life = useUseCase(liveId ?? '', liveId !== null).data?.state
  const report = view.report
  const { stations, unjoined } = stepLineOf(view.blocks)
  const sandbox = sandboxLine(view)
  const added = report ? addedWords(report.fixed.length) : null
  return (
    <Card
      title={draftedTitle(view)}
      pill={<Head view={view} revision={view.revision} life={life} />}
      status={inN8nWords(view) ?? (send.line !== null ? <span role="status">{send.line}</span> : undefined)}
      actions={<Foot view={view} send={send} onProblem={setProblem} />}
    >
      {stations.length > 0 ? <RunLine stations={stations} unjoined={unjoined} arrivedLive={null} settled={null} small noRun wraps /> : null}
      {report ? (
        <p className={styles['said']} data-in-short>
          <Words segments={report.in_short} />
        </p>
      ) : null}
      {view.simulation ? <DraftedSimulation simulation={view.simulation} deploy={deployShown(view)} /> : null}
      {sandbox?.refused ? (
        <p className={styles['said']} data-sandbox>
          {sandbox.words}
        </p>
      ) : null}
      {view.refinement ? <Refinement view={view} refinement={view.refinement} fixIsButton={send.fixIsButton} /> : null}
      <BuiltHow sandbox={sandbox?.refused ? null : (sandbox?.words ?? null)} added={added} />
      {(report?.set_for_you ?? []).map((said, index) => (
        <p key={index} className={styles['note']} data-set-for-you>
          <Words segments={said} />
        </p>
      ))}
      {report && report.keys_not_checked.length > 0 ? (
        <p className={styles['note']} data-keys-not-checked>
          <Words segments={report.keys_not_checked} />
        </p>
      ) : null}
      <ApprovalSteps view={view} onProblem={setProblem} />
      <RiskNotes view={view} />
      <WayOut view={view} />
      {view.replaced_waiting ? <p className={styles['note']}>{CANCELLED_WAITING_WORDS}</p> : null}
      <DeployLines view={view} />
      {view.state === 'draft' && view.notes.length > 0 ? (
        <ul className={styles['notes']} data-n8n-notes>
          {view.notes.map((note) => (
            <li key={note} className={styles['note']}>
              {note}
            </li>
          ))}
        </ul>
      ) : null}
      <DraftedSettings view={view} ask={ask} />
      <ChecksBeforeDeploy view={view} />
      {problem ?? send.problem ? (
        <p className={styles['problem']} role="alert">
          {problem ?? send.problem}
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
  if (view.risky === 0) return report && highRiskWords(view.needs) === null ? <p className={styles['said']}>{riskyWords(0)}</p> : null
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
