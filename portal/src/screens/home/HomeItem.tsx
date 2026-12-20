import { useId, useState, type AnimationEvent, type CSSProperties, type ReactNode } from 'react'
import { Link } from '../../ui/Link'
import { useChatNavigate } from '../../ui/fromChat'
import { useErrorWords } from '../../api/context'
import { useDeployAgain } from '../../api/draftedQueries'
import { useLatch } from '../../api/latch'
import { newIdempotencyKey } from '../../api/idempotency'
import { usePutAway, type PutAwayOf } from '../../api/homeQueries'
import { RetriedFirst, useMe, useModelOff, useRetry, useStartRun, type RetryAfter } from '../../api/queries'
import { useDisplayName } from '../../api/people'
import { useWorkflowChange } from '../../api/changeQueries'
import type { DraftItem, LiveCheckItem, Me, WaitingItem } from '../../api/types'
import { PlannerBot } from '../../ui/PlannerBot'
import { Button, ButtonLink } from '../../ui/Button'
import { cx } from '../../ui/cx'
import { IconAlert, IconChevronRight, IconExternal, IconInfo, IconShield, IconX, type Icon } from '../../ui/icons'
import { OpenButton, OpenLink } from '../../ui/OpenItem'
import { useAfterPanelAction, useShownInPanel } from '../../ui/sidePanel'
import { useRunPlace } from '../run/place'
import { pressTestAgain } from '../run/testAgain'
import { liveCheckLine, mayOpenInN8n } from '../liveCheckWords'
import { useOpenSandbox } from '../workflows/Change'
import { UseNewNamesButton } from '../workflows/MovedRepositories'
import { sandboxOf } from '../workflows/sandboxChange'
import { SetN8nPasswordAfter, WithN8nLogin } from '../workflows/N8nLoginHint'
import { movedPress, movedStep, viewerOf } from '../workflows/workflow'
import { draftPath } from './card'
import { useNote } from './ChatProvider'
import { actionsOf, CONNECT_ABOVE, draftWords, isModelNeed, lineOf, movedStepOf, NO_MODEL_TITLE, openPathOf, panelItemOf, retriedFirstWords, retryProblem, waitingWords, wordsOf, type Action, type Need, type Tone } from './home'
import { markToneOf, type MarkTone } from './needTabs'
import { ProtoIcon } from './ProtoIcon'
import { Tile, type TileTone } from '../../ui/Tile'
import styles from './Home.module.css'

/** A row's mark tone as the tile paints it: gold for what waits on the person, red for what broke, blue for news. */
const TILE_OF: Record<MarkTone, TileTone> = { stop: 'stop', wait: 'wait', info: 'blue' }

const TONE_ICON: Record<Tone, Icon> = { wait: IconShield, tool: IconShield, bad: IconAlert, info: IconInfo, off: IconX }

export interface Motion {
  readonly glide: string
  readonly arrive: boolean
  readonly stagger: number
  readonly leaving: boolean
  readonly onAnimationEnd: ((event: AnimationEvent) => void) | undefined
}

function motionProps({ glide, arrive, stagger, leaving, onAnimationEnd }: Motion) {
  return {
    className: cx(leaving && styles['leaving'], !leaving && arrive && styles['arrive']),
    style: { '--i': stagger } as CSSProperties,
    'data-glide': glide,
    'aria-hidden': leaving || undefined,
    inert: leaving || undefined,
    onAnimationEnd,
  }
}

/**
 * Where a Retry press leaves the person. A press takes Retry away as the run moves on, so in a place that follows the run, or in the
 * side panel, that place's heading takes focus. Anywhere else a retry the platform took opens the run, so the person sees it go. A
 * press another Operator beat is said where the person is, naming who retried it.
 */
export function useRetryAfter(runId: string): RetryAfter {
  const navigate = useChatNavigate()
  const backToTop = useAfterPanelAction()
  const place = useRunPlace()
  const note = useNote()
  const me = useMe().data?.id
  const nameOf = useDisplayName()
  const say = place?.say ?? note
  const focus = backToTop ?? place?.focus ?? null
  return {
    retried: () => (focus ? focus() : navigate(`/runs/${runId}`)),
    retriedFirst: (by) => {
      say(retriedFirstWords(by, me, nameOf))
      ;(focus ?? focusPageHeading)()
    },
  }
}

const focusPageHeading = () => document.querySelector<HTMLElement>('main h1')?.focus()

/** Retries a stopped run. While the side panel shows the run, the chat hides its own Retry, because the panel has it. */
export function RetryButton({ runId, label, primary, describedBy }: { runId: string; label: string; primary: boolean; describedBy: string }) {
  const retry = useRetry(runId, useRetryAfter(runId))
  const latch = useLatch()
  const words = useErrorWords()
  const inPanel = useShownInPanel({ kind: 'run', id: runId })
  const press = () => latch.run((settled) => retry.mutate(undefined, { onSettled: settled }))
  if (inPanel) return null
  return (
    <>
      <Button variant={primary ? 'primary' : 'secondary'} loading={retry.isPending} onClick={press} aria-describedby={describedBy}>
        {label}
      </Button>
      {retry.isError && !(retry.error instanceof RetriedFirst) ? (
        <p className={styles['problem']} role="alert">
          {retryProblem(retry.error, words)}
        </p>
      ) : null}
    </>
  )
}

/** Starts the check of the workflow again, as Check again does, and opens its run so the person sees it go. */
export function TestAgainButton({ useCaseId, label, primary, describedBy }: { useCaseId: string; label: string; primary: boolean; describedBy: string }) {
  const navigate = useChatNavigate()
  const start = useStartRun()
  const latch = useLatch()
  const words = useErrorWords()
  const [key] = useState(newIdempotencyKey)
  const press = () => pressTestAgain(latch, start.mutate, { useCaseId, idempotencyKey: key }, (runId) => navigate(`/runs/${runId}`))
  return (
    <>
      <Button variant={primary ? 'primary' : 'secondary'} loading={start.isPending} onClick={press} aria-describedby={describedBy}>
        {label}
      </Button>
      {start.isError ? (
        <p className={styles['problem']} role="alert">
          {`Could not start the check. ${words(start.error)}`}
        </p>
      ) : null}
    </>
  )
}

/** Opens the workflow's copy in n8n, in a new tab, for the row of a write in n8n's block that no longer fits. */
export function OpenInN8nButton({ useCaseId, label, primary, describedBy }: { useCaseId: string; label: string; primary: boolean; describedBy: string }) {
  const open = useOpenSandbox(useCaseId)
  return (
    <>
      <WithN8nLogin>
        <Button variant={primary ? 'primary' : 'secondary'} icon={IconExternal} loading={open.pending} onClick={open.press} aria-describedby={describedBy}>
          {label}
          <span className="visually-hidden"> (opens in a new tab)</span>
        </Button>
      </WithN8nLogin>
      {open.problem ? (
        <p className={styles['problem']} role="alert">
          {open.problem}
          <SetN8nPasswordAfter problem={open.problem} />
        </p>
      ) : null}
    </>
  )
}

function ActionButton({ action, primary, describedBy }: { action: Action; primary: boolean; describedBy: string }) {
  if (action.kind === 'n8n') return <OpenInN8nButton useCaseId={action.useCaseId} label={action.label} primary={primary} describedBy={describedBy} />
  if (action.kind === 'retry') return <RetryButton runId={action.runId} label={action.label} primary={primary} describedBy={describedBy} />
  if (action.kind === 'rename') return <UseNewNamesButton useCaseId={action.useCaseId} label={action.label} primary={primary} describedBy={describedBy} />
  if (action.kind === 'test') return <TestAgainButton useCaseId={action.useCaseId} label={action.label} primary={primary} describedBy={describedBy} />
  if (action.item) {
    return (
      <OpenButton item={action.item} to={action.to} variant={primary ? 'primary' : 'secondary'} aria-describedby={describedBy}>
        {action.label}
      </OpenButton>
    )
  }
  return (
    <ButtonLink to={action.to} variant={primary ? 'primary' : 'secondary'} aria-describedby={describedBy}>
      {action.label}
    </ButtonLink>
  )
}

/** After why a workflow was turned off because a system moved, the next step its page's banner offers, once the platform has answered. */
function MovedStep({ need }: { need: Need }) {
  const useCaseId = movedStepOf(need)
  return useCaseId === null ? null : <StepOf useCaseId={useCaseId} />
}

/** The press for a workflow turned off because a system moved, which names the step its page's banner offers (`movedPress`). */
function useMovedPress(need: Need): string {
  const useCaseId = movedStepOf(need)
  return movedPress(useDeployAgain(useCaseId ?? '', useCaseId !== null).data)
}

function StepOf({ useCaseId }: { useCaseId: string }) {
  const step = movedStep(useDeployAgain(useCaseId, true).data)
  return step === null ? null : <> {step}</>
}

interface NeedProps {
  readonly need: Need
  readonly card: boolean
  /** Its action is not the page's main button. */
  readonly quiet?: boolean
  /** Connect a model is already on the page, above the list. */
  readonly connectAbove?: boolean
  readonly now: Date
  readonly motion: Motion
}

/** Whether this person may open the workflow's copy in n8n, by the rule the workflow's page uses. Only asked for a live check row of n8n's block. */
export function useMayOpenInN8n(useCaseId: string | null, me: Me | undefined): boolean {
  const n8nAccess = me?.n8n_access === true
  const operator = me ? viewerOf(me).operator : false
  const sandbox = sandboxOf(useWorkflowChange(useCaseId ?? '', { enabled: useCaseId !== null && n8nAccess && operator }))
  return mayOpenInN8n({ n8nAccess, operator, canChange: sandbox.kind === 'offered' && sandbox.offer.can_change })
}

/**
 * Under a live check's tile, what no longer fits and who can fix it (ADR 0067), the sentence the workflow's page and the row in a list
 * say, by the same rule for who may open the copy in n8n. The tile is a link to the workflow's page, where its button is.
 */
function LiveCheckNext({ item }: { item: LiveCheckItem }) {
  const mayOpenN8n = useMayOpenInN8n(item.live_check.fix_by === 'n8n_copy' ? item.use_case_id : null, useMe().data)
  return <span className={styles['needNext']}>{liveCheckLine(item.live_check, mayOpenN8n)}</span>
}

export function NeedItem({ need, card, quiet = false, connectAbove = false, now, motion }: NeedProps) {
  const titleId = useId()
  const modelOff = useModelOff()
  const me = useMe().data
  const mayOpenN8n = useMayOpenInN8n(need.kind === 'live_check' && need.item.live_check.fix_by === 'n8n_copy' ? need.item.use_case_id : null, me)
  const pointsUp = connectAbove && modelOff && isModelNeed(need)
  const words = pointsUp ? { ...wordsOf(need, now, modelOff, mayOpenN8n), title: NO_MODEL_TITLE, meta: CONNECT_ABOVE, note: null } : wordsOf(need, now, modelOff, mayOpenN8n)
  const moved = useMovedPress(need)
  const actions = pointsUp ? [] : actionsOf(need, modelOff, moved, mayOpenN8n)
  const Icon = TONE_ICON[words.tone]
  const { className, ...moving } = motionProps(motion)
  const icon = (
    <span className={cx(styles['icon'], styles[words.tone])}>
      <Icon size={20} />
    </span>
  )
  if (!card) {
    const [first] = actions
    return (
      <li className={cx(styles['row'], className)} data-home-item={need.key} data-kind={need.kind} {...moving}>
        {icon}
        <div className={styles['rowText']}>
          <b id={titleId}>{words.title}</b>
          <span className={styles['rowMeta']}>{words.meta}</span>
          {(need.kind === 'stopped' || need.kind === 'declined' || need.kind === 'question') && words.note ? <span className={styles['rowMeta']}>{words.note}</span> : null}
          {words.why ? (
            <span className={styles['rowWhy']}>
              <b>AI troubleshooter:</b> {words.why}
              <MovedStep need={need} />
            </span>
          ) : null}
        </div>
        {first ? <ActionButton action={first} primary={false} describedBy={titleId} /> : null}
      </li>
    )
  }
  return (
    <li className={cx(styles['card'], className)} data-home-item={need.key} data-kind={need.kind} {...moving}>
      {icon}
      <div className={styles['cardBody']}>
        <h4 id={titleId} className={styles['cardTitle']}>
          {words.title}
        </h4>
        <p className={styles['cardMeta']}>{words.meta}</p>
        {words.lines.length > 0 ? (
          <ul className={styles['lines']} aria-label="What it would change">
            {words.lines.map((line, index) => (
              <li key={`${index}-${line}`}>{line}</li>
            ))}
          </ul>
        ) : null}
        {words.note ? <p className={styles['note']}>{words.note}</p> : null}
        {words.why ? (
          <div className={styles['says']}>
            <PlannerBot size={30} still />
            <p>
              <b>AI troubleshooter</b>
              {words.why}
              <MovedStep need={need} />
            </p>
          </div>
        ) : null}
        <div className={styles['buttons']}>
          {actions.map((action, index) => (
            <ActionButton key={action.label} action={action} primary={index === 0 && !quiet} describedBy={titleId} />
          ))}
        </div>
      </div>
    </li>
  )
}

/** What of this row a person puts away: a request nobody answered, or a change another Admin made. Null for a row that leaves by itself. */
const putAwayOf = (need: Need): PutAwayOf | null =>
  need.kind === 'unanswered' ? { kind: 'unanswered', approvalId: need.item.approval_id } : need.kind === 'news' ? { kind: 'news', changeId: need.item.id } : null

/** Takes a row off this person's list. The row leaves, so focus goes to the panel's heading or the page's. */
function PutAway({ of, describedBy }: { of: PutAwayOf; describedBy: string }) {
  const backToTop = useAfterPanelAction()
  const putAway = usePutAway(of, backToTop ?? focusPageHeading)
  const latch = useLatch()
  const words = useErrorWords()
  return (
    <>
      <Button small loading={putAway.isPending} onClick={() => latch.run((settled) => putAway.mutate(undefined, { onSettled: settled }))} aria-describedby={describedBy}>
        Put away
      </Button>
      {putAway.isError ? (
        <p className={styles['problem']} role="alert">
          {`Could not put it away. ${words(putAway.error)}`}
        </p>
      ) : null}
    </>
  )
}

/**
 * One tile of Needs you as the sketch draws it: a mark in the tile’s tone, what it is about in bold, what happened, and a chevron. The
 * whole row opens the item, beside the chat when the chat drew it and as its page anywhere else. A request nobody answered also has its
 * next step, and a change another Admin made what changed, with Put away in both looks, because nothing else takes the row off the list.
 */
/** The icon on a plain row's tile: a shield for a yes, a message for a question or reply, a clock for a request that ended, and a cross or alert for what broke. */
function plainIcon(need: Need, tone: 'err' | 'wait'): ReactNode {
  switch (need.kind) {
    case 'approval':
    case 'deploy':
    case 'confirmation':
      return <ProtoIcon name="shield" size={17} />
    case 'question':
    case 'reply':
      return <ProtoIcon name="question" size={17} />
    case 'unanswered':
      return <ProtoIcon name="clock" size={17} />
    case 'news':
      return <ProtoIcon name="info" size={17} />
    default:
      return <ProtoIcon name={tone === 'err' ? 'stop' : 'alert'} size={17} />
  }
}

export function NeedRow({ need, now, tile = false, plain = false, state }: { need: Need; now: Date; tile?: boolean; /** Home's look (Direction B): a white row, a small tinted icon tile, a bold title and a grey second line. */ plain?: boolean; /** Passed to the link, so the page it opens knows where it was opened from. */ state?: unknown }) {
  const { tone, subject, rest } = lineOf(need, now)
  const wordsId = useId()
  const item = panelItemOf(need)
  const to = openPathOf(need)
  const away = putAwayOf(need)
  // A turned-off workflow's tile says the next step the platform gives, so the person reads what to do without opening it.
  const rich = tile || plain
  const next = rich && need.kind === 'fix' ? wordsOf(need, now).why : null
  const words = (
    <>
      {plain ? (
        <Tile small tone={TILE_OF[markToneOf(need, tone)]}>
          {plainIcon(need, tone)}
        </Tile>
      ) : tile ? (
        <span className={styles['mark']} aria-hidden="true">
          {tone === 'err' ? <IconX size={18} /> : <IconAlert size={18} />}
        </span>
      ) : (
        <span className={styles['dot']} aria-hidden="true" />
      )}
      <span className={styles['needText']}>
        <span id={wordsId} className={plain ? styles['needWords'] : undefined}>
          {plain ? (
            <>
              <b className={styles['needTitle']}>{subject}</b>{' '}
              <span className={styles['needSub']}>{rest}</span>
            </>
          ) : (
            <>
              <b>{subject}</b> {rest}
            </>
          )}
        </span>
        {next ? (
          <span className={styles['needNext']}>
            {next}
            <MovedStep need={need} />
          </span>
        ) : null}
        {rich && need.kind === 'live_check' ? <LiveCheckNext item={need.item} /> : null}
        {away ? <span className={styles['needNext']}>{wordsOf(need, now).note}</span> : null}
      </span>
      {plain ? (
        <span className={styles['arr']} aria-hidden="true">
          <ProtoIcon name="right" size={17} />
        </span>
      ) : (
        <IconChevronRight size={16} aria-hidden="true" />
      )}
    </>
  )
  return (
    <li className={away ? styles['dismissible'] : undefined} data-home-item={need.key} data-kind={need.kind} data-tone={tone}>
      {item ? (
        <OpenLink item={item} to={to} state={state} className={styles['need']}>
          {words}
        </OpenLink>
      ) : (
        <Link to={to} state={state} className={styles['need']}>
          {words}
        </Link>
      )}
      {away ? <PutAway of={away} describedBy={wordsId} /> : null}
    </li>
  )
}

export function WaitingRow({ item, now, motion }: { item: WaitingItem; now: Date; motion: Motion }) {
  const words = waitingWords(item, now)
  const { className, ...moving } = motionProps(motion)
  return (
    <li className={className} data-waiting={item.run_id} {...moving}>
      <Link to={words.to} className={styles['rowLink']}>
        <span>
          <span className={styles['rowName']}>{words.name}</span>
          <span className={styles['rowSub']}>{words.sub}</span>
        </span>
        <IconChevronRight size={16} />
      </Link>
    </li>
  )
}

export function DraftRow({ draft, now, arrive, stagger }: { draft: DraftItem; now: Date; arrive: boolean; stagger: number }) {
  const words = draftWords(draft, now)
  return (
    <li className={arrive ? styles['arrive'] : undefined} style={{ '--i': stagger } as CSSProperties} data-draft={draft.draft_id}>
      <Link to={draftPath(draft.draft_id)} className={styles['rowLink']}>
        <span>
          <span className={styles['rowName']}>{words.name}</span>
          <span className={styles['rowSub']}>{words.sub}</span>
        </span>
        <IconChevronRight size={16} />
      </Link>
    </li>
  )
}
