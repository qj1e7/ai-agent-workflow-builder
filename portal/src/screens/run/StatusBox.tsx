import type { ReactNode } from 'react'
import { IconAlert, IconCheck, IconClock, IconInfo, IconPlay, IconShield, type Icon } from '../../ui/icons'
import type { StageTone } from './words'
import styles from './StatusBox.module.css'

const MARK: Readonly<Record<StageTone, Icon>> = { ok: IconCheck, wait: IconShield, bad: IconAlert, new: IconPlay, quiet: IconInfo }

/** What the status box says for each state of the run: a bold heading and one line. The line is empty where the page says the rest itself. */
export interface StatusWords {
  readonly heading: string
  readonly line: string
  readonly tone: StageTone
}

/**
 * The run page's status box (Direction B): a tinted box with an icon tile, a bold heading, one line and the page's own buttons. It only
 * says where the run stands. Every button in it is one the page already had, so it holds no rule of its own.
 */
export function StatusBox({ heading, line, tone, children }: StatusWords & { children?: ReactNode }) {
  const Mark = tone === 'wait' && line === '' ? IconClock : MARK[tone]
  return (
    <div className={styles['box']} data-tone={tone} data-status-box>
      <span className={styles['tile']} aria-hidden="true">
        <Mark size={22} />
      </span>
      <div className={styles['words']}>
        <p className={styles['heading']}>{heading}</p>
        {line ? <p className={styles['line']}>{line}</p> : null}
      </div>
      {children ? <div className={styles['actions']}>{children}</div> : null}
    </div>
  )
}
