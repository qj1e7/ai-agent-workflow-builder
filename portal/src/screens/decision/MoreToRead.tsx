import type { MouseEvent } from 'react'
import type { MoreBelow } from './card'
import styles from './DecisionCard.module.css'

/** Takes the reader there without a step in the browser's history, and the keyboard with them. */
function go(event: MouseEvent, id: string): void {
  const target = document.getElementById(id)
  if (!target) return
  event.preventDefault()
  target.scrollIntoView({ block: 'start' })
  target.focus({ preventScroll: true })
}

/** Above the buttons: what the card doesn't show whole, with a way to the rest. It asks for no click. Nothing when the card shows it all. */
export function MoreToRead({ parts }: { parts: readonly MoreBelow[] }) {
  if (parts.length === 0) return null
  return (
    <p data-more-to-read className={styles['below']}>
      {parts.map(({ said, read, id }) => (
        <span key={id}>
          {said}{' '}
          <a href={`#${id}`} onClick={(event) => go(event, id)}>
            {read}
          </a>{' '}
        </span>
      ))}
    </p>
  )
}
