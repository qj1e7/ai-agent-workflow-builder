import { useState } from 'react'
import type { ApprovalActionView, ApprovalView } from '../../api/types'
import { DecisionCard } from '../decision/DecisionCard'
import { InFull } from '../decision/InFull'
import { AskDetails } from './ApprovalAsk'
import { Change, DecideActions } from './ApprovalGate'
import { canDecideNow, type Decision } from './decision'
import { noticeLine, previewOf, whyNotYou } from './happened'
import { QuestionThread } from './QuestionThread'
import { useFocusAfter, type Questions } from './questions'
import type { NameOf, Party } from './words'
import styles from './RunDecision.module.css'
import panels from './panels.module.css'

/** One write as a small preview: its title, a one-line gist of its text, and the whole of it, exactly as it will be written, behind "Show full text". */
function Ticket({ action }: { action: ApprovalActionView }) {
  const { title, gist } = previewOf(action)
  const [open, setOpen] = useState(false)
  return (
    <details className={styles['ticket']} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>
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
  const shownBelow = { ...approval, actions: [], guards: [], read: [] }

  return (
    <div className={styles['decision']}>
      <DecisionCard card={card} heading="h2">
        {decision.error ? (
          <p className={panels['error']} role="alert">
            {decision.error}
          </p>
        ) : null}
        {why ? <p>{why}</p> : null}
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
        <Ticket key={index} action={action} />
      ))}
      {/* Approving passes the items on with a proposal too, so the Approver sees them either way. */}
      <AskDetails approval={approval} />
      <InFull card={card} from={shownBelow} heading="h3" />
    </div>
  )
}
