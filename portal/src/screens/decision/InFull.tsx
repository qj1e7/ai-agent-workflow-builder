import { useId } from 'react'
import type { DecisionCard } from '../../api/types'
import { cutTexts } from './card'
import styles from './DecisionCard.module.css'

/** Each text the card cut short, whole, so the Approver can read all of it before they decide. Nothing when none was cut. */
export function InFull({ card, from, heading: Heading }: { card: DecisionCard; from: unknown; heading: 'h2' | 'h3' }) {
  const title = useId()
  const texts = cutTexts(card, from)
  if (texts.length === 0) return null
  return (
    <section className={styles['full']} aria-labelledby={title} data-in-full>
      <Heading id={title}>In full</Heading>
      <dl>
        {texts.map(({ label, text }) => (
          <div key={text}>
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
