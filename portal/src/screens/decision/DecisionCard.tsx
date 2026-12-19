import { useId, type ReactNode, type Ref } from 'react'
import type { DecisionCard as Card, DecisionLine } from '../../api/types'
import { Pill, type PillTone } from '../../ui/Pill'
import styles from './DecisionCard.module.css'

const TONE: Readonly<Record<Card['state'], PillTone>> = { waiting: 'wait', approved: 'ok', declined: 'bad', ended: 'quiet', invalid: 'bad' }

/** One line of the card. A piece we didn't write is a text node of its own, so it is never markup or a link, and can't turn our words around. */
export function Line({ line }: { line: DecisionLine }): ReactNode {
  return line.map((piece, index) => (piece.ours ? <span key={index}>{piece.text}</span> : <bdi key={index}>{piece.text}</bdi>))
}

interface DecisionCardProps {
  readonly card: Card
  /** Its title's level in the page it leads. */
  readonly heading: 'h1' | 'h2'
  /** The version needs two Approvers for its risk, so the line that says so stands out. */
  readonly highRisk?: boolean
  /** Where it stands, for a page that moves focus there once this person answered. */
  readonly standsRef?: Ref<HTMLParagraphElement>
  /** What the request writes, as small cards between the title and the rows. Only the page that shows the writes whole passes it. */
  readonly lead?: ReactNode
  /** What this person can do about it now. The card itself holds no button (ADR 0075, section 3). */
  readonly children?: ReactNode
}

/**
 * The decision card (ADR 0075): what an approval request says, in the lines platform-api wrote, in its order. It adds no words of its
 * own, so the app, the Teams channel and the practice drawer can't disagree. The AI summary sits in its own box under code's lines.
 */
export function DecisionCard({ card, heading: Heading, highRisk = false, standsRef, lead, children }: DecisionCardProps) {
  const title = useId()
  return (
    <article className={styles['card']} aria-labelledby={title} data-decision-card={card.state}>
      <div className={styles['body']}>
        <div className={styles['head']}>
          <Heading id={title} tabIndex={-1}>
            <Line line={card.title} />
          </Heading>
          <Pill tone={TONE[card.state]} data-card-tag>
            {card.tag}
          </Pill>
        </div>
        {lead}
        <dl className={styles['rows']}>
          {card.rows.map((row, at) => (
            <div key={at} data-about={row.about}>
              <dt>{row.label}</dt>
              <dd>
                {row.lines.map((line, index) => (
                  <p key={index} data-high-risk={(highRisk && row.about === 'risk' && index === 0) || undefined}>
                    <Line line={line} />
                  </p>
                ))}
              </dd>
            </div>
          ))}
        </dl>
        {card.ai_summary ? (
          <div className={styles['ai']} data-ai-summary>
            <b>{card.ai_summary.label}</b>
            <p>
              <bdi>{card.ai_summary.text}</bdi>
            </p>
          </div>
        ) : null}
        {card.stands.length > 0 ? (
          <p className={styles['stands']} ref={standsRef} tabIndex={-1} data-stands>
            <Line line={card.stands} />
          </p>
        ) : null}
        {children ? <div className={styles['foot']}>{children}</div> : null}
      </div>
    </article>
  )
}
