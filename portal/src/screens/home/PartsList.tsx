import type { ReactNode } from 'react'
import type { PartView, PlannerReply } from '../../api/types'
import { useDrafted } from '../../api/draftedQueries'
import { useWatchlist } from '../../api/queries'
import { useOperatorsSay } from '../../shell/OperatorsNote'
import { buttonClassName } from '../../ui/Button'
import { cx } from '../../ui/cx'
import { IconCheck, IconX } from '../../ui/icons'
import { leftOutWords } from '../workflows/workflow'
import { useAsker } from './asker'
import { askTheTeamOfCant } from './AskTheTeam'
import { CrossNext } from './CrossNext'
import { crossLabel, crossWords, leftoverParts, MARK_WORDS, watchlistRuns, type CrossContext, type Mark } from './parts'
import styles from './PartsList.module.css'

/** One row of a parts list: their words or the part’s name, its mark, and what happened to it. */
export interface Part {
  readonly key: string
  readonly mark: Mark
  readonly label: ReactNode
  readonly body: ReactNode
  /** The label and the body use the full row, under the mark, as a cross does. */
  readonly wide?: boolean
}

function MarkIcon({ mark }: { mark: Mark }) {
  if (mark === 'ok') return <IconCheck size={13} strokeWidth={3} />
  if (mark === 'no') return <IconX size={12} strokeWidth={3} />
  if (mark === 'note') return <>!</>
  return <>?</>
}

/** Every part of a request with its mark (spec 6.5). The mark is said in words for a screen reader, so it is never colour alone. */
export function PartsList({ parts, short = false, label = 'Each part of your request' }: { parts: readonly Part[]; short?: boolean; label?: string }) {
  if (parts.length === 0) return null
  return (
    <ul className={styles['parts']} data-short={short || undefined} aria-label={label}>
      {parts.map((part) => (
        <li key={part.key} className={styles['part']} data-mark={part.mark} data-part={part.key} data-wide={part.wide || part.mark === 'no' || undefined}>
          <span className={styles['mark']} aria-hidden="true">
            <MarkIcon mark={part.mark} />
          </span>
          <span className={styles['label']}>
            <span className="visually-hidden">{MARK_WORDS[part.mark]}: </span>
            {part.label}
          </span>
          <span className={styles['body']}>{part.body}</span>
        </li>
      ))}
    </ul>
  )
}

/** The runtime’s crosses and questions as rows. Each gets its own next step where it has one, and `more` adds another, such as Ask the team. */
export function crossParts(parts: readonly PartView[], context: CrossContext = {}, more?: (part: PartView) => ReactNode): Part[] {
  return parts.map((part, index) => ({
    key: `cross-${String(index)}`,
    mark: part.mark === 'question' ? 'ask' : 'no',
    label: crossLabel(part, context.when, context.short),
    body: (
      <>
        <span>{crossWords(part, context)}</span>
        {more?.(part)}
        <CrossNext part={part} />
      </>
    ),
  }))
}

/**
 * The clauses an answer didn’t read, above its card. A time one software can’t have of its own is offered to the whole Software
 * watchlist, as a request they send: the Planner answers it with the edit card, so nothing changes until they save it. Above a
 * drafted card, a part the Planner can't do yet has Ask the team, with what they typed, as on the set-up card. That lasts until the
 * first draft is done: the drafter reads the whole request and may have built the part, so the crosses give way to the line the
 * workflow's page has, which says what to check (team lead, 16 Dec 2026).
 */
export function Leftovers({ reply, ask, typed }: { reply: PlannerReply; ask?: (text: string) => void; typed?: string }) {
  // The drafted card's own read, shared through the cache: a draft the drafter couldn't make draws no crosses.
  const drafted = useDrafted(reply.answer === 'draft_started' ? (reply.drafted_id ?? '') : '')
  const parts = leftoverParts(reply, drafted.data?.state, drafted.data?.words || typed)
  const watchlist = useWatchlist({ enabled: parts.some((part) => part.reason === 'own_time') })
  const operators = useOperatorsSay()
  const operator = useAsker() === 'operator'
  if (parts.length === 0) return null
  if (reply.answer === 'draft_started') {
    if (drafted.isPending) return null
    if (drafted.data && (drafted.data.state !== 'drafting' || drafted.data.revision > 1)) {
      return <p className={styles['check']}>{leftOutWords({ state: 'draft', agents: [], left_out: parts.map((part) => part.text), instruction: typed ?? '' })}</p>
    }
  }
  const team = reply.answer === 'draft_started' && typed !== undefined ? askTheTeamOfCant(typed) : null
  const offer = (part: PartView) => {
    if (team) return team(part)
    if (!ask || !operator || part.reason !== 'own_time') return null
    const words = watchlistRuns(part.text)
    return (
      <button type="button" className={cx(buttonClassName(), styles['offer'])} onClick={() => ask(words)}>
        {words}
      </button>
    )
  }
  return (
    <div className={styles['leftovers']}>
      <PartsList parts={crossParts(parts, { watchlist: watchlist.data?.schedule ?? null, operators }, offer)} />
    </div>
  )
}
