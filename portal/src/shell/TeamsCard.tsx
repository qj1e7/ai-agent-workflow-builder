import type { MouseEvent } from 'react'
import { useNavigate } from 'react-router'
import type { AdaptiveCard, CardElement, CardOpenUrl, CardTextRun } from '../api/types'
import { buttonClassName } from '../ui/Button'
import { cx } from '../ui/cx'
import styles from './TeamsCard.module.css'

/*
 * Draws the Adaptive Card the platform posts to Teams (ADR 0036), for the practice copy. It knows
 * only the parts the platform's card uses: TextBlock, RichTextBlock with TextRun, Container,
 * ColumnSet with its Columns, and Action.OpenUrl, with the sizes, quiet text and soft boxes Teams
 * draws. A card the practice copy kept from before 20 Dec 2026 may still have a coloured top band
 * or lines between rows, and is drawn as it was. Every text is drawn as text. The platform keeps its markdown-free headings in
 * TextBlocks and everything else in TextRuns, which Teams shows as written too.
 */

/** The path inside the app when the address is the app's own, so the practice copy opens it without a reload. */
export function inAppPath(url: string, origin: string): string | null {
  try {
    const parsed = new URL(url)
    return parsed.origin === origin ? `${parsed.pathname}${parsed.search}${parsed.hash}` : null
  } catch {
    return null
  }
}

function isWebAddress(url: string): boolean {
  try {
    const { protocol } = new URL(url)
    return protocol === 'https:' || protocol === 'http:'
  } catch {
    return false
  }
}

function tone(run: CardTextRun): string | undefined {
  return run.color && run.color !== 'default' ? run.color : undefined
}

function Run({ run }: { run: CardTextRun }) {
  const look = {
    'data-color': tone(run),
    'data-size': run.size ?? undefined,
    'data-subtle': run.isSubtle ? '' : undefined,
    'data-italic': run.italic ? '' : undefined,
  }
  return run.weight === 'bolder' ? <strong {...look}>{run.text}</strong> : <span {...look}>{run.text}</span>
}

function Element({ element }: { element: CardElement }) {
  switch (element.type) {
    case 'TextBlock':
      return (
        <p
          className={cx(styles['block'], element.weight === 'bolder' && styles['heading'])}
          data-size={element.size ?? undefined}
          data-subtle={element.isSubtle ? '' : undefined}
          data-spacing={element.spacing ?? undefined}
          data-separator={element.separator ? '' : undefined}
        >
          {element.text}
        </p>
      )
    case 'RichTextBlock':
      return (
        <p className={styles['block']} data-spacing={element.spacing ?? undefined}>
          {element.inlines.map((run, index) => (
            <Run key={index} run={run} />
          ))}
        </p>
      )
    case 'Container':
      return (
        <div className={styles['box']} data-style={element.style} data-bleed={element.bleed ? '' : undefined} data-spacing={element.spacing ?? undefined}>
          {element.items.map((item, index) => (
            <Element key={index} element={item} />
          ))}
        </div>
      )
    case 'ColumnSet':
      return (
        <div className={styles['columns']} data-spacing={element.spacing ?? undefined}>
          {element.columns.map((column, index) => (
            <div
              key={index}
              className={styles['column']}
              data-width={column.width === 'auto' || column.width === 'stretch' ? column.width : 'fixed'}
              data-center={column.verticalContentAlignment === 'center' ? '' : undefined}
              style={column.width.endsWith('px') ? { flexBasis: column.width } : undefined}
            >
              {column.items.map((item, at) => (
                <Element key={at} element={item} />
              ))}
            </div>
          ))}
        </div>
      )
  }
}

function OpenUrl({ action, onOpen }: { action: CardOpenUrl; onOpen: () => void }) {
  const navigate = useNavigate()
  if (!isWebAddress(action.url)) return null
  function open(event: MouseEvent<HTMLAnchorElement>): void {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    const path = inAppPath(action.url, window.location.origin)
    if (path === null) return
    event.preventDefault()
    onOpen()
    void navigate(path)
  }
  return (
    <a className={buttonClassName(action.style === 'positive' ? 'primary' : 'secondary')} href={action.url} onClick={open}>
      <svg viewBox="0 0 24 24" width={17} height={17} fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
        <path d="M5 12h14M13 6l6 6-6 6" />
      </svg>
      {action.title}
    </a>
  )
}

/** The card's parts. The caller draws the frame, as Teams draws the message around a card. */
export function AdaptiveCardView({ card, onOpen }: { card: AdaptiveCard; onOpen: () => void }) {
  return (
    <>
      {card.body.map((element, index) => (
        <Element key={index} element={element} />
      ))}
      {card.actions.length > 0 ? (
        <div className={styles['actions']}>
          {card.actions.map((action, index) => (
            <OpenUrl key={index} action={action} onOpen={onOpen} />
          ))}
        </div>
      ) : null}
    </>
  )
}
