import { useId, useRef, useState, type ReactNode } from 'react'
import { NavigationType, useNavigationType } from 'react-router'
import { tourMark } from '../../tour/mark'
import { cx } from '../../ui/cx'
import { useGlide, usePresence } from '../../ui/presence'
import type { Need, Needs } from './home'
import { NeedItem, NeedRow } from './HomeItem'
import styles from './Home.module.css'

export interface Arrival {
  readonly page: boolean
  readonly arrive: (key: string) => boolean
  readonly stagger: (key: string) => number
}

export function useArrival(firstKeys: readonly string[]): Arrival {
  const firstLoadOrBack = useNavigationType() === NavigationType.Pop
  const [first] = useState(() => new Map(firstKeys.map((key, index) => [key, index])))
  return {
    page: !firstLoadOrBack,
    arrive: (key) => !firstLoadOrBack || !first.has(key),
    stagger: (key) => first.get(key) ?? 0,
  }
}

function Count({ value }: { value: number }) {
  const [first] = useState(value)
  const changed = value !== first
  return (
    <span key={changed ? value : 'first'} className={cx(styles['count'], changed && styles['bump'])}>
      {value}
    </span>
  )
}

type Drawn = ReturnType<typeof usePresence<Need>>[number]

interface ItemsProps {
  readonly items: readonly Drawn[]
  readonly now: Date
  readonly arrival: Arrival
  readonly quiet: boolean
  readonly connectAbove: boolean
}

/** Needs you's one list. It glides its own rows when one leaves, so a row never jumps. */
function NeedsItems({ items, now, arrival, quiet, connectAbove }: ItemsProps) {
  const list = useRef<HTMLUListElement>(null)
  useGlide(list)
  return (
    <ul ref={list} className={styles['needs']} aria-label="Needs you">
      {items.map(({ key, item, leaving, onAnimationEnd }, index) => (
        <NeedItem
          key={key}
          need={item}
          card={index === 0}
          quiet={quiet}
          connectAbove={connectAbove}
          now={now}
          motion={{ glide: key, arrive: arrival.arrive(key), stagger: arrival.stagger(key) + 1, leaving, onAnimationEnd }}
        />
      ))}
    </ul>
  )
}

function NeedsList({ needs, now, arrival, quiet, connectAbove }: { needs: readonly Need[]; now: Date; arrival: Arrival; quiet: boolean; connectAbove: boolean }) {
  const shown = usePresence(needs, (need) => need.key)
  return <NeedsItems items={shown} now={now} arrival={arrival} quiet={quiet} connectAbove={connectAbove} />
}

interface NeedsSectionProps {
  readonly needs: Needs
  readonly now: Date
  readonly arrival: Arrival
  readonly more: ReactNode
  readonly whenNone: ReactNode
  /** No main button: another answer on the page has it. */
  readonly quiet?: boolean
  /** The id a link to this section points at. */
  readonly anchor?: string
  /** The page has Connect a model above the list, so the model's row points to it instead of offering a second one. */
  readonly connectAbove?: boolean
}

/** Needs you on Home. `whenNone` is what shows with nothing in it, or null to show nothing. */
export function NeedsSection({ needs, now, arrival, more, whenNone, quiet = false, anchor, connectAbove = false }: NeedsSectionProps) {
  const headingId = useId()
  if (needs.shown.length === 0 && whenNone === null) return null
  return (
    <section id={anchor} className={cx(styles['section'], arrival.page && styles['arrive'])} aria-labelledby={headingId} {...(needs.shown.length > 0 ? tourMark('needs-you') : {})}>
      <h2 id={headingId}>
        Needs you <Count value={needs.total} />
      </h2>
      {needs.shown.length > 0 ? <NeedsList needs={needs.shown} now={now} arrival={arrival} quiet={quiet} connectAbove={connectAbove} /> : whenNone}
      {more}
    </section>
  )
}

/**
 * Needs you as one list, one link per row, with no buttons, so every place says a row in the same words and tone. `tiles` draws
 * them as the sketch's bright tiles (Home); otherwise they are compact rows (the chat's card, the side panel). `more` follows.
 */
export function NeedRows({ needs, now, more, tiles = false, plain = false, label = 'Needs you', state }: { needs: readonly Need[]; now: Date; more: ReactNode; tiles?: boolean; /** Home's white rows with a tinted icon tile. */ plain?: boolean; label?: string; state?: unknown }) {
  if (needs.length === 0) return null
  return (
    <div className={cx(styles['plain'], tiles && styles['tiles'], plain && styles['listed'])}>
      <ul className={styles['needRows']} aria-label={label}>
        {needs.map((need) => (
          <NeedRow key={need.key} need={need} now={now} tile={tiles} plain={plain} state={state} />
        ))}
      </ul>
      {more}
    </div>
  )
}
