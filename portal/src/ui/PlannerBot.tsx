import { useId, type CSSProperties } from 'react'
import styles from './PlannerBot.module.css'

/**
 * 'sorry' is Home's "I can't do that". The run states are the same faces as the Orbs: 'waiting' looks up, 'error' frowns
 * with brows, 'success' smiles with closed happy eyes, 'stopped' has its eyes shut.
 */
export type BotState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'sorry' | 'waiting' | 'error' | 'success' | 'stopped'

const EYE = '#f3fdff'

function Features({ state }: { state: BotState }) {
  const eye = (x: number, y: number, height: number) => (
    <rect x={x - 3} y={y - height / 2} width="6" height={height} rx={Math.min(3, height / 2)} fill={EYE} />
  )
  const [left, right, line] = [23, 41, 34]
  const eyes =
    state === 'sorry' ? (
      <path d="M19 35l8-3M45 32l-8 3" stroke={EYE} strokeWidth="3.6" strokeLinecap="round" fill="none" />
    ) : state === 'stopped' ? (
      <>
        {eye(left, line + 2, 2.4)}
        {eye(right, line + 2, 2.4)}
      </>
    ) : state === 'waiting' ? (
      <>
        {eye(left, line - 3, 8)}
        {eye(right, line - 3, 8)}
      </>
    ) : (
      <>
        {eye(left, line, 12)}
        {eye(right, line, 12)}
      </>
    )
  const brows =
    state === 'error' ? (
      <path d="M17.5 26l8-3M46.5 26l-8-3" stroke={EYE} strokeWidth="2.4" strokeLinecap="round" fill="none" />
    ) : null
  const happy =
    state === 'success' ? (
      <path data-part="happy" d="M19.8 36q3.2-6.4 6.4 0M37.8 36q3.2-6.4 6.4 0" stroke={EYE} strokeWidth="3" strokeLinecap="round" fill="none" />
    ) : null
  const mouth =
    state === 'speaking' ? (
      <g className={styles['wave']}>
        {[-6, -3, 0, 3, 6].map((dx) => (
          <rect key={dx} x={32 + dx - 0.9} y="41.5" width="1.8" height="5" rx="0.9" fill={EYE} />
        ))}
      </g>
    ) : state === 'thinking' ? (
      <g className={styles['think']}>
        {[-4.5, 0, 4.5].map((dx) => (
          <circle key={dx} cx={32 + dx} cy="44" r="1.6" fill={EYE} />
        ))}
      </g>
    ) : state === 'sorry' ? (
      <path d="M28.5 43.5q3.5-2.4 7 0" stroke={EYE} strokeWidth="2.2" strokeLinecap="round" fill="none" />
    ) : null
  return (
    <>
      {brows}
      <g className={styles['eyes']} data-part="eyes">
        {eyes}
      </g>
      {happy}
      {mouth}
    </>
  )
}

interface PlannerBotProps {
  readonly state?: BotState
  readonly size?: number
  /** Counts keystrokes, so each one lights the ears once while someone types. */
  readonly keys?: number
  /** How far the eyes lean toward the caret, from -1 to 1. */
  readonly look?: number
  /** Where the Planner is one face among many, it holds still at rest instead of breathing when it appears. */
  readonly still?: boolean
}

/**
 * The Planner as Direction B draws it: a round blue robot with a dark visor and two glowing eyes. The face is for the
 * eye only. The words beside it say the same thing, so it is hidden from screen readers.
 */
export function PlannerBot({ state = 'idle', size = 128, keys = 0, look = 0, still = false }: PlannerBotProps) {
  const id = useId()
  const body = `${id}b`
  return (
    <svg
      className={styles['bot']}
      data-state={state}
      data-still={still || undefined}
      viewBox="0 0 64 64"
      width={size}
      height={size}
      aria-hidden="true"
      focusable="false"
      style={{ '--lx': `${(look * 1.9).toFixed(2)}px` } as CSSProperties}
    >
      <defs>
        <linearGradient id={body} x1="0.15" y1="0" x2="0.7" y2="1">
          <stop stopColor="#679fff" />
          <stop offset="0.6" stopColor="#2560ed" />
          <stop offset="1" stopColor="#1440b8" />
        </linearGradient>
      </defs>
      <g className={styles['body']}>
        <path d="M32 2C16 2 3 14 3 32v6c0 16 12 23 29 23s29-7 29-23v-6C61 14 48 2 32 2Z" fill={`url(#${body})`} />
        <path d="M14 16Q29 -4 48 13" fill="none" stroke="#fff" strokeOpacity="0.32" strokeWidth="2" strokeLinecap="round" />
        <rect x="9" y="20" width="46" height="29" rx="14.5" fill="#10265e" stroke="#8bbcff" strokeWidth="1.7" />
        <g key={`k${String(keys)}`} className={keys > 0 ? styles['ping'] : undefined}>
          <Features state={state} />
        </g>
      </g>
    </svg>
  )
}
