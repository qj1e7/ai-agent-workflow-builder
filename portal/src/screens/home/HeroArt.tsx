import { PlannerBot, type BotState } from '../../ui/PlannerBot'
import { ToolIcon } from './ToolIcon'
import styles from './Planner.module.css'

/**
 * The picture above Home's question: the Planner between two tool tiles, with dotted links. It uses the Visor bot, so it breathes, listens
 * and thinks as it did in the box. It is for the eye only, and every motion in it already stops when motion is reduced.
 */
export function HeroArt({ state, keys, look }: { state: BotState; keys: number; look: number }) {
  return (
    <div className={styles['art']} aria-hidden="true" data-hero-art>
      <svg className={styles['artLines']} viewBox="0 0 262 84" focusable="false">
        <g fill="none" stroke="var(--run)" strokeOpacity="0.55" strokeWidth="1.6" strokeDasharray="3 4">
          <path d="M54 53h20q8 0 8-8t8-8h24M150 49h21q10 0 10-10t10-10h24" />
        </g>
        <g fill="var(--surface)" stroke="var(--line-strong)">
          <rect x="12" y="29" width="46" height="46" rx="14" transform="rotate(-9 35 52)" />
          <rect x="204" y="6" width="46" height="46" rx="14" transform="rotate(9 227 29)" />
        </g>
        <g fill="var(--run)" fillOpacity="0.6">
          <path d="M79 4l2 6 6 2-6 2-2 6-2-6-6-2 6-2zM187 59l1.5 5 5 1.5-5 1.5-1.5 5-1.5-5-5-1.5 5-1.5z" />
          <circle cx="166" cy="8" r="2" />
          <circle cx="68" cy="73" r="2" />
        </g>
        <g color="var(--ink)" transform="translate(22,39) rotate(-9,13,13)">
          <ToolIcon tool="github" size={26} />
        </g>
        <g color="var(--action)" transform="translate(214,16) rotate(9,13,13)">
          <ToolIcon tool="jira" size={26} />
        </g>
      </svg>
      <span className={styles['artBot']}>
        <PlannerBot state={state} size={72} keys={keys} look={look} />
      </span>
    </div>
  )
}
