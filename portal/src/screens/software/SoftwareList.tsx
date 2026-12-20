import type { ReactNode } from 'react'
import type { WatchedSoftwareView } from '../../api/types'
import { cx } from '../../ui/cx'
import { Pill, type PillTone } from '../../ui/Pill'
import { ProtoAlert, ProtoDone, ProtoList, ProtoRight, ProtoStop } from '../../ui/protoIcons'
import { Tile, type TileTone } from '../../ui/Tile'
import type { Icon } from '../../ui/icons'
import { newestOf, oursOf, rowNote, stateOf, watchRank } from './software'
import styles from './Software.module.css'

/** A software's tile on the page's list, tinted by its state as Direction B tints it: a cross when it can't be found, a warning when it is behind or moved, a tick when it is up to date, a list otherwise. */
const TILE: Readonly<Partial<Record<PillTone, { readonly Mark: Icon; readonly tone: TileTone }>>> = {
  bad: { Mark: ProtoStop, tone: 'stop' },
  wait: { Mark: ProtoAlert, tone: 'wait' },
  ok: { Mark: ProtoDone, tone: 'done' },
  on: { Mark: ProtoDone, tone: 'done' },
  good: { Mark: ProtoDone, tone: 'done' },
}
const PLAIN_TILE = { Mark: ProtoList, tone: 'blue' } as const

interface ListProps {
  readonly rows: readonly WatchedSoftwareView[]
  readonly checkedBy: string | null
  readonly label: string
  readonly now: Date
  /** The page draws the list on a surface of its own. In a card it is left flush, so a card holds no box inside it. */
  readonly surface?: boolean
  /** Draws the row's one link (or button), with the classes and cells to put in it. The page links to the software, the chat opens it beside itself. */
  readonly open: (row: WatchedSoftwareView, className: string, cells: ReactNode) => ReactNode
}

/**
 * The one list of watched software, on the watchlist's page and in the chat's panel and cards, so both say the same words in the same order:
 * its name and what checks it, the version you run, the newest, and its pill, each in a column that lines up on every row. Urgent first.
 * The two headings are drawn once, for the eye. Each cell names itself for a screen reader, and on a narrow list for everyone.
 */
export function SoftwareList({ rows, checkedBy, label, now, surface = false, open }: ListProps) {
  if (rows.length === 0) return null
  const sorted = [...rows].sort((a, b) => watchRank(a) - watchRank(b))
  return (
    <div className={cx(styles['table'], surface && styles['surface'])}>
      <div className={styles['cols']} aria-hidden="true">
        <span>You run</span>
        <span>Newest</span>
      </div>
      <ul className={styles['list']} aria-label={label}>
        {sorted.map((row) => {
          const state = stateOf(row)
          const { Mark, tone } = TILE[state.tone] ?? PLAIN_TILE
          const cells = (
            <>
              {surface ? (
                <Tile tone={tone} className={styles['rowTile']}>
                  <Mark size={21} />
                </Tile>
              ) : null}
              <span className={styles['who']}>
                <b>{row.name}</b>
                <span className={styles['src']}>{rowNote(row, now, checkedBy)}</span>
              </span>
              <span className={styles['ver']} data-col="ours">
                <span className={styles['cellLabel']}>You run</span>{' '}
                {oursOf(row).version}
              </span>
              <span className={styles['ver']} data-col="newest">
                <span className={styles['cellLabel']}>Newest</span>{' '}
                {newestOf(row).version}
              </span>
              <Pill tone={state.tone}>{state.words}</Pill>
              {surface ? <ProtoRight size={17} className={styles['rowArrow']} /> : null}
            </>
          )
          return (
            <li key={row.id} data-status={row.status} data-software-id={row.id}>
              {open(row, styles['rowLink'] ?? '', cells)}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
