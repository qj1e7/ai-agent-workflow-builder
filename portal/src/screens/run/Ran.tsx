import { useId, useState } from 'react'
import type { RanWords } from './happened'
import styles from './RunPage.module.css'

/** How many of the found items show before "Show all". */
export const ITEMS_SHOWN = 5

interface RanProps {
  readonly words: RanWords
  /** What the run's own state says when it has no "Changed nothing." to say. */
  readonly ending: string
}

/**
 * What a finished run that read says it did, in the order a person wants it: what it found, the items themselves, where the notice
 * went, and that nothing was changed. The rest of a long list waits behind Show all.
 */
export function Ran({ words, ending }: RanProps) {
  const [all, setAll] = useState(false)
  const listId = useId()
  const { items } = words
  const shown = all ? items : items.slice(0, ITEMS_SHOWN)
  return (
    <>
      {words.lead ? <p className={styles['found']}>{words.lead}</p> : null}
      {items.length > 0 ? (
        <>
          <ul id={listId} className={styles['foundList']} aria-label="What was found">
            {shown.map((item) => (
              <li key={item.key}>
                <b>{item.key}</b> {item.title}
              </li>
            ))}
          </ul>
          {items.length > ITEMS_SHOWN ? (
            <button type="button" className={styles['linkButton']} aria-expanded={all} aria-controls={listId} onClick={() => setAll(!all)}>
              {all ? 'Show fewer' : `Show all ${String(items.length)}`}
            </button>
          ) : null}
        </>
      ) : null}
      {words.where ? <p>{words.where}</p> : null}
      <p className={words.changed ? styles['changed'] : undefined}>{words.changed ?? ending}</p>
    </>
  )
}
