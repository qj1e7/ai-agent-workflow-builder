import type { DecisionCard } from '../../api/types'
import { cutTexts, IN_FULL_ID } from './card'
import styles from './DecisionCard.module.css'

/** Each text the card cut short, whole, so the Approver can read all of it before they decide. Nothing when none was cut. */
export function InFull({ card, heading: Heading }: { card: DecisionCard; heading: 'h2' | 'h3' }) {
  const texts = cutTexts(card)
  if (texts.length === 0) return null
  return (
    <section className={styles['full']} aria-labelledby={IN_FULL_ID} data-in-full>
      <Heading id={IN_FULL_ID} tabIndex={-1}>
        In full
      </Heading>
      <dl>
        {texts.map(({ label, text }, index) => (
          <div key={index}>
            <dt>{label}</dt>
            <dd>
              <bdi>{text}</bdi>
            </dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
