import { useCallback, useEffect, useRef, useState, type SyntheticEvent } from 'react'
import { useHome } from '../api/homeQueries'
import { useApproval, useApprovals, useRuns, useTeamsMessages } from '../api/queries'
import { useTeamsPosts } from '../api/teamsQueries'
import type { ApprovalView, Me, RunState, RunView, TeamsPostOut, TeamsStubMessage } from '../api/types'
import { APPROVE, canDecideNow, partyOf, useDecision, type Decision } from '../screens/run/decision'
import { cardTime } from '../screens/run/words'
import { tourMark } from '../tour/mark'
import { Button, ButtonLink } from '../ui/Button'
import { IconInfo, IconX } from '../ui/icons'
import { Note } from '../ui/Note'
import { motionAllowed } from '../ui/motion'
import { wrapTabIn } from '../ui/sidePanel'
import { ChatIcon } from './icons'
import { PRODUCT } from './product'
import { AdaptiveCardView } from './TeamsCard'
import styles from './TeamsPanel.module.css'

export const TEAMS_TITLE = 'Practice Teams'
export const TEAMS_EMPTY_WORDS = 'No messages yet. When a run stops or needs an approval, its message shows here.'
const TEAMS_NOTE = 'Practice copy. Nothing reaches the real Teams. But Approve and Decline are real.'

export interface DrawerWords {
  readonly tour: string | null
  readonly note: string
  readonly empty: string
  readonly failed: string
}

// Only an unset connection routes notices to practice. A saved connection that can't be used sends them nowhere (ADR 0063).
export function teamsDrawerWords(rows: readonly Pick<TeamsPostOut, 'kind' | 'state' | 'channel'>[] | undefined): DrawerWords {
  const failed = 'Can’t load the practice messages.'
  const approvals = rows?.find((row) => row.kind === 'approvals')
  if (!approvals) return { tour: null, note: 'Practice copy. But Approve and Decline here are real.', empty: 'No practice messages yet.', failed }
  if (approvals.state === 'not_connected') {
    return { tour: 'This inbox receives approval requests and alerts about stopped runs.', note: TEAMS_NOTE, empty: TEAMS_EMPTY_WORDS, failed }
  }
  if (approvals.state !== 'connected') {
    const tour = 'Approval notices can’t reach Teams. Check Approvals for pending requests.'
    return { tour, note: `Practice copy. ${tour} But Approve and Decline here are real.`, empty: 'No practice messages yet.', failed }
  }
  const where = approvals.channel ?? 'the approval requests channel'
  return {
    tour: `Approval requests and alerts about stopped runs go to ${where} in Microsoft Teams.`,
    note: `Practice copy. Live approval requests and stopped runs go to ${where} in Teams, not here. But Approve and Decline here are real.`,
    empty: `No practice messages. Live ones go to ${where} in Teams.`,
    failed,
  }
}

export function useTeamsDrawerWords(): DrawerWords {
  const posts = useTeamsPosts()
  return teamsDrawerWords(posts.isError ? undefined : posts.data?.rows)
}

export const BADGE_POLL_MS = 30_000
export const BADGE_MAX_ASKS = 9
/** The badge counts only runs waiting for a yes, so it reads only those. */
const WAITING: readonly RunState[] = ['awaiting_approval']
const SHOWN_MESSAGES = 20
const CLOSE_MS = 220

export interface WaitingCount {
  readonly count: number
  readonly atLeast: boolean
}

export function teamsLabel({ count, atLeast }: WaitingCount): string {
  if (count === 0) return TEAMS_TITLE
  if (atLeast) return `${TEAMS_TITLE}, ${count} or more approvals waiting for you`
  return `${TEAMS_TITLE}, ${count === 1 ? '1 approval' : `${count} approvals`} waiting for you`
}

export function badgeText({ count, atLeast }: WaitingCount): string | null {
  if (count === 0) return null
  return atLeast ? `${count}+` : String(count)
}

export interface BadgeAsks {
  readonly ids: readonly string[]
  readonly more: boolean
}

/** The platform says whether this person can decide each waiting run. Only it knows who owns or retried a run. */
export function badgeAsks(runs: readonly RunView[], messages: readonly TeamsStubMessage[]): BadgeAsks {
  const posted = new Set(messages.flatMap((message) => (message.approval_id === null ? [] : [message.approval_id])))
  const ids = runs
    .filter((run) => run.state === 'awaiting_approval')
    .filter((run) => run.you_can_decide)
    .filter((run) => posted.has(run.approval.approval_id))
    .sort((a, b) => b.started_at.localeCompare(a.started_at))
    .map((run) => run.approval.approval_id)
  return { ids: ids.slice(0, BADGE_MAX_ASKS), more: ids.length > BADGE_MAX_ASKS }
}

function linkOf(message: TeamsStubMessage): string {
  if (message.link.startsWith('/')) return message.link
  return message.approval_id === null ? `/runs/${message.run_id}` : `/approvals/${message.approval_id}`
}

/**
 * The message as a real Teams channel shows it: the platform's Adaptive Card, with one link to the
 * approval page and no Approve or Decline button (ADR 0036). An Approver who may decide also gets TeamsDecide under it.
 */
export function MessageBody({ message, onOpen }: { message: TeamsStubMessage; onOpen: () => void }) {
  return (
    <div className={styles['card']}>
      {message.card ? (
        <AdaptiveCardView card={message.card} onOpen={onOpen} />
      ) : (
        <>
          <p>{message.text}</p>
          <div className={styles['buttons']}>
            <ButtonLink to={linkOf(message)} onClick={onOpen}>
              Open in {PRODUCT}
            </ButtonLink>
          </div>
        </>
      )}
    </div>
  )
}

export const SEE_EVERY_ITEM = 'See every item on the approval page before you decide.'

/**
 * Approve and Decline in the practice copy, for an Approver the platform says may decide this request, and nothing for anyone else:
 * the card's own button opens the approval page. It posts the same decision as the run page, with the same digest, so the platform
 * checks the person and the request again at the write (ADR 0036, changed 26 Nov 2026).
 */
export function TeamsDecide({ approval, decision }: { approval: ApprovalView | undefined; decision: Pick<Decision, 'pending' | 'recorded' | 'steps' | 'error' | 'decide'> }) {
  if (!approval) return null
  const busy = decision.pending !== null
  if (decision.recorded !== null) return <p role="status">{decision.recorded === 'approve' ? 'You approved this.' : 'You declined this.'}</p>
  // After a conflict the next read hides the buttons, and the person still needs to know why.
  if (!canDecideNow(approval, decision)) return decision.error ? <p role="alert">{decision.error}</p> : null
  // The card shows only a few items, cut short, and the Approver must see every item in full before deciding.
  if (approval.read.length > 0) return <p>{SEE_EVERY_ITEM}</p>
  return (
    <>
      <div className={styles['buttons']}>
        <Button variant="primary" loading={decision.pending === 'approve'} disabled={busy && decision.pending !== 'approve'} onClick={() => decision.decide(APPROVE)}>
          Approve
        </Button>
        <Button loading={decision.pending === 'decline'} disabled={busy && decision.pending !== 'decline'} onClick={() => decision.decide({ verdict: 'decline', reason: null })}>
          Decline
        </Button>
      </div>
      {decision.error ? <p role="alert">{decision.error}</p> : null}
    </>
  )
}

function DecideHere({ approvalId, me }: { approvalId: string; me: Me }) {
  const approval = useApproval(approvalId).data
  const decision = useDecision(approval, partyOf(approval, me.id), undefined, 'practice_drawer')
  return <TeamsDecide approval={approval} decision={decision} />
}

export function Message({ message, me, onOpen }: { message: TeamsStubMessage; me: Me; onOpen: () => void }) {
  return (
    <li className={styles['message']} data-approval-id={message.approval_id ?? undefined}>
      <div>
        <p className={styles['meta']}>
          <b>{PRODUCT}</b> · {cardTime(message.ts, new Date())}
        </p>
        <MessageBody message={message} onOpen={onOpen} />
        {/* The Approvals API serves run approvals only. A deploy approval is decided on its own page, and a Tell notice asks for nothing. */}
        {message.run_id === null || message.approval_id === null ? null : <DecideHere approvalId={message.approval_id} me={me} />}
      </div>
    </li>
  )
}

/** Like a Teams channel, the panel shows its newest message at the bottom, and stays there as messages load, until the person scrolls. */
function useStuckToBottom(): (node: HTMLDivElement | null) => (() => void) | undefined {
  return useCallback((node: HTMLDivElement | null) => {
    const grows = node?.querySelector('[data-grows]')
    if (!node || !grows || typeof ResizeObserver !== 'function') return undefined
    let stuck = true
    const release = () => {
      stuck = false
    }
    const watch = new ResizeObserver(() => {
      if (stuck) node.scrollTop = node.scrollHeight
    })
    watch.observe(grows)
    node.addEventListener('wheel', release, { passive: true })
    node.addEventListener('touchmove', release, { passive: true })
    node.addEventListener('keydown', release)
    return () => {
      watch.disconnect()
      node.removeEventListener('wheel', release)
      node.removeEventListener('touchmove', release)
      node.removeEventListener('keydown', release)
    }
  }, [])
}

/** The drawer's top bar and its note, as Direction B draws them (ADR 0081). Close says its word, so it is no icon to guess. */
export function DrawerHead({ note, onClose }: { note: string; onClose: () => void }) {
  return (
    // The head and its note stay at the top together while the messages scroll, so the note is always in view.
    <div className={styles['top']}>
      <div className={styles['head']}>
        <h2>Microsoft Teams</h2>
        <button type="button" className={styles['close']} aria-label="Close Teams" onClick={onClose} data-close="">
          <IconX size={16} />
          Close
        </button>
      </div>
      <div className={styles['note']}>
        <Note tone="info">
          <IconInfo size={18} strokeWidth={1.8} />
          <div>{note}</div>
        </Note>
      </div>
    </div>
  )
}

export function Drawer({ me, onClose, onOpen }: { me: Me; onClose: () => void; onOpen: () => void }) {
  const messages = useTeamsMessages({ poll: true })
  const words = useTeamsDrawerWords()
  const shown = (messages.data ?? []).slice(-SHOWN_MESSAGES)
  const channel = shown.at(-1)?.channel
  const inner = useStuckToBottom()

  return (
    <div className={styles['inner']} ref={inner}>
      <DrawerHead note={words.note} onClose={onClose} />
      <p className={styles['channel']}>
        {channel ? <b># {channel}</b> : null}
        <span className={styles['signedIn']}>
          {channel ? ' · ' : ''}signed in as {me.display}
        </span>
      </p>
      <div data-grows="">
        {shown.length > 0 ? (
          <ol className={styles['messages']} aria-label="Messages">
            {shown.map((message) => (
              <Message key={message.id} message={message} me={me} onOpen={onOpen} />
            ))}
          </ol>
        ) : messages.isError ? (
          // A failed read is never shown as an empty list: Try again reads it once more.
          <div className={styles['empty']} role="alert">
            <p>{words.failed}</p>
            <Button onClick={() => void messages.refetch()}>Try again</Button>
          </div>
        ) : (
          <p className={styles['empty']}>{messages.isPending ? 'Loading messages' : words.empty}</p>
        )}
      </div>
    </div>
  )
}

/** Deploy approvals this person may decide wait for them too, and the platform lists them on Home, so the badge adds the same number Needs you shows. */
export function withDeploys({ count, atLeast }: WaitingCount, deploys: number): WaitingCount {
  return { count: count + deploys, atLeast }
}

function useWaitingForYou(person: Me | null): WaitingCount {
  const enabled = person !== null
  const messages = useTeamsMessages({ poll: BADGE_POLL_MS, enabled })
  const runs = useRuns({ poll: BADGE_POLL_MS, enabled, states: WAITING })
  const asks = badgeAsks(runs.data ?? [], messages.data ?? [])
  const approvals = useApprovals(asks.ids, { poll: BADGE_POLL_MS })
  const count = approvals.filter((query) => query.data?.you_can_decide === true).length
  const home = useHome({ enabled })
  return withDeploys({ count, atLeast: asks.more && count === asks.ids.length }, home.data?.deploy_approvals.length ?? 0)
}

interface TeamsButtonProps {
  readonly person: Me | null
  /** The rail draws the button as one of its items. */
  readonly className: string | undefined
  readonly labelClassName: string | undefined
  readonly countClassName: string | undefined
}

export function TeamsButton({ person, className, labelClassName, countClassName }: TeamsButtonProps) {
  const [open, setOpen] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const returnFocus = useRef(true)
  const waiting = useWaitingForYou(person)
  const label = teamsLabel(waiting)
  const badge = badgeText(waiting)
  const drawn = open && person !== null

  // Chrome may put first focus on the panel's scrolling area, so focus goes to Close itself.
  // A press before the person is known opens an empty dialog, and Close gets focus once the drawer is drawn.
  useEffect(() => {
    const node = dialog.current
    if (!open || !node) return
    if (!node.open) node.showModal()
    if (drawn) node.querySelector<HTMLElement>('[data-close]')?.focus()
  }, [open, drawn])

  function close(focusButton = true): void {
    const node = dialog.current
    if (!node?.open) return
    returnFocus.current = focusButton
    if (!motionAllowed()) {
      node.close()
      return
    }
    node.dataset['leaving'] = ''
    window.setTimeout(() => {
      delete node.dataset['leaving']
      node.close()
    }, CLOSE_MS)
  }

  function onCancel(event: SyntheticEvent<HTMLDialogElement>): void {
    event.preventDefault()
    close()
  }

  function onClosed(): void {
    setOpen(false)
    if (returnFocus.current) button.current?.focus()
    returnFocus.current = true
  }

  return (
    <>
      <button ref={button} type="button" className={className} aria-label={label} title={label} onClick={() => setOpen(true)} {...tourMark('teams')}>
        <ChatIcon size={19} />
        <span className={labelClassName}>{TEAMS_TITLE}</span>
        {badge ? (
          <span className={countClassName} data-tone="wait" aria-hidden="true">
            {badge}
          </span>
        ) : null}
      </button>
      {/* A press on the dimmed page beside the drawer closes it, as Escape does from the keyboard. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <dialog
        ref={dialog}
        className={styles['drawer']}
        aria-label={TEAMS_TITLE}
        onCancel={onCancel}
        onClose={onClosed}
        // Tab goes round inside the drawer, however few messages it holds.
        onKeyDown={(event) => wrapTabIn(event.currentTarget, document.activeElement, event)}
        onClick={(event) => {
          if (event.target === event.currentTarget) close()
        }}
      >
        {drawn ? <Drawer me={person} onClose={() => close()} onOpen={() => close(false)} /> : null}
      </dialog>
    </>
  )
}
