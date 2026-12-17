import { useState } from 'react'
import type { ApprovalActionView, ApprovalView, DecisionPiece } from '../../api/types'
import { DecisionCard } from '../decision/DecisionCard'
import { cutBelow, type MoreBelow } from '../decision/card'
import { InFull } from '../decision/InFull'
import { MoreToRead } from '../decision/MoreToRead'
import { AskDetails, WHAT_IT_READ_ID } from './ApprovalAsk'
import { Change, DecideActions } from './ApprovalGate'
import { canDecideNow, type Decision } from './decision'
import { noticeLine, previewOf, whyNotYou } from './happened'
import { QuestionThread } from './QuestionThread'
import { useFocusAfter, type Questions } from './questions'
import type { NameOf, Party } from './words'
import styles from './RunDecision.module.css'
import panels from './panels.module.css'

/** One write as a small preview: its title, a one-line gist of its text, and the whole of it, exactly as it will be written, behind "Show full text". */
function Ticket({ action, id }: { action: ApprovalActionView; id: string | undefined }) {
  const { title, gist } = previewOf(action)
  const [open, setOpen] = useState(false)
  return (
    <details className={styles['ticket']} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary id={id}>
        <span className={styles['preview']}>
          <b>{title}</b>
          {gist ? <span className={styles['gist']}>{gist}</span> : null}
        </span>
        <span className={styles['more']}>{open ? 'Hide full text' : 'Show full text'}</span>
      </summary>
      <div className={styles['full']}>
        <Change action={action} />
      </div>
    </details>
  )
}

const FIRST_CHANGE_ID = 'each-change'

/** What platform-api shortens before the card: a ticket's title, the end of an item's value, or an item's fields past the eighth. `full` marks what the card cut itself. */
const isShortened = ({ text, full }: DecisionPiece): boolean => typeof full !== 'string' && (text.includes('…') || /· and \d+ more$/.test(text))

/** What this request holds that its card shows only in part, each with its place on the page. */
function moreBelow({ actions, card, read }: ApprovalView): readonly MoreBelow[] {
  const theirs = (about: 'happens' | 'read') => card.rows.filter((row) => row.about === about).flatMap((row) => row.lines.flatMap((line) => line.filter((piece) => !piece.ours)))
  const items = theirs('read')
  return [
    ...cutBelow(card),
    ...(actions.length > 0 && theirs('happens').some(isShortened) ? [{ said: 'A change is cut short.', read: 'Read each change in full below', id: FIRST_CHANGE_ID }] : []),
    ...(read.length > items.length || items.some(isShortened) ? [{ said: 'The card shows only part of what the run read.', read: 'Read each item in full below', id: WHAT_IT_READ_ID }] : []),
  ]
}

export interface RunDecisionProps {
  readonly approval: ApprovalView
  /** What was found, built from the run's own facts. Null when the run read no one release. */
  readonly found: string | null
  readonly decision: Pick<Decision, 'pending' | 'recorded' | 'steps' | 'error' | 'decide'>
  /** The quick reasons Decline offers, from declineReasons in decision.ts. */
  readonly reasons: readonly string[]
  /** Who sees the reason with the record, and answers questions, by name. */
  readonly requester: string
  readonly questions: Questions
  readonly me: string | undefined
  readonly party: Party | null
  readonly nameOf: NameOf
  readonly now: Date
}

/**
 * What a run page and its side panel lead with while the run holds a request, in every state: the decision card, whose words are
 * platform-api's (ADR 0075), with Approve, Decline and Ask for an Approver who may decide, or why not for anyone else. Under it,
 * what the card doesn't hold: the questions, then each write, each next step and each item in full.
 * The platform checks the digest and the deciding person again at the write, so nothing here is the check.
 */
export function RunDecision({ approval, found, decision, reasons, requester, questions, me, party, nameOf, now }: RunDecisionProps) {
  const { card } = approval
  const waiting = card.state === 'waiting'
  const canDecide = waiting && canDecideNow(approval, decision)
  // Once this person's decision is recorded, the request offers them nothing more, though the next read may take a while to say so.
  const why = waiting && !canDecide ? whyNotYou(decision.recorded === null ? approval.why_not : 'decided_earlier_step', party) : null
  const notice = waiting ? noticeLine(decision.steps ?? approval.steps, now) : null
  const thread = useFocusAfter<HTMLHeadingElement>()

  return (
    <div className={styles['decision']}>
      <DecisionCard card={card} heading="h2">
        {decision.error ? (
          <p className={panels['error']} role="alert">
            {decision.error}
          </p>
        ) : null}
        {why ? <p>{why}</p> : null}
        {canDecide ? <MoreToRead parts={moreBelow(approval)} /> : null}
        {canDecide ? (
          <div className={styles['choices']}>
            <DecideActions decision={decision} reasons={reasons} requester={requester} questions={questions} thread={thread} />
          </div>
        ) : null}
        {notice ? <p className={panels['small']}>{notice}</p> : null}
      </DecisionCard>
      <QuestionThread approval={approval} me={me} nameOf={nameOf} answer={questions.answer} heading={thread} level={3} />
      {found ? <p className={styles['found']}>{found}</p> : null}
      {approval.actions.map((action, index) => (
        <Ticket key={index} action={action} id={index === 0 ? FIRST_CHANGE_ID : undefined} />
      ))}
      {/* Approving passes the items on with a proposal too, so the Approver sees them either way. */}
      <AskDetails approval={approval} />
      <InFull card={card} heading="h3" />
    </div>
  )
}
