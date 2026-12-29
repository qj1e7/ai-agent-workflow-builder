import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { HomeOut } from '../../api/types'
import { cx } from '../../ui/cx'
import { InChat } from '../../ui/fromChat'
import { NARROW, useMediaQuery } from '../../ui/media'
import { Segmented } from '../../ui/Segmented'
import { focusAfterClose, isWide, OpensInPanel, panelKey, type PanelItem, type PanelOpener } from '../../ui/sidePanel'
import type { Page } from './AnswerCards'
import { DRAFT_NOT_SAVED, DRAFTS_FULL, useChat, type OpenPanel } from './ChatProvider'
import { PinnedLine } from './PinnedLine'
import { PANEL_HEADING, PANEL_ID, SidePanel } from './SidePanel'
import { Thread } from './Thread'
import { readyForReview } from './discovery'
import { DiscardPlan } from './PlanView'
import { isAnswer } from './threadState'
import styles from './Planner.module.css'

interface ChatViewProps {
  readonly home: HomeOut
  readonly now: Date
  readonly page: Page
  /** The Planner's box, docked at the bottom. */
  readonly box: ReactNode
  /** Home's toast, drawn in the dock above the box, so it never covers the box or a card's buttons. */
  readonly toast: ReactNode
  readonly onNewChat: () => void
}

export const NEWEST = '#thread-h + ol > li:last-child'

const openersOf = (root: HTMLElement | null, item: PanelItem): HTMLElement[] => [...(root?.querySelectorAll<HTMLElement>(`[data-opens="${panelKey(item)}"]`) ?? [])]

/**
 * Home once the first message is sent (the sketch's chat): the needs strip on top, the conversation scrolling in the middle, and
 * the box and New chat docked at the bottom. The scroll position is kept by the chat, so coming back from another page
 * finds the conversation where it was left. An item opened from a card shows in the side panel beside it (spec 3.3).
 */
export function ChatView({ home, now, page, box, toast, onNewChat }: ChatViewProps) {
  const chat = useChat()
  const layout = useRef<HTMLDivElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const restored = useRef(false)
  const shownCount = useRef(chat.thread.messages.length)
  const [overflows, setOverflows] = useState(false)
  const { scroll } = chat

  useLayoutEffect(() => {
    restored.current = false
    const top = scroll.get()
    if (scroller.current) scroller.current.scrollTop = top
    // The cards under it are drawn again, so a position beyond the first draw is applied once they have their height.
    const frame = requestAnimationFrame(() => {
      if (scroller.current && Math.abs(scroller.current.scrollTop - top) > 1) scroller.current.scrollTop = top
      restored.current = true
    })
    return () => cancelAnimationFrame(frame)
  }, [scroll])

  const count = chat.thread.messages.length
  useLayoutEffect(() => {
    if (count > shownCount.current) scroller.current?.querySelector(NEWEST)?.scrollIntoView({ block: 'nearest' })
    shownCount.current = count
  }, [count])

  // An answer takes the place of its "answering" line, so the count stays the same and the answer, often a tall card, would
  // land below the fold. It is brought into view from its top. An answer already there when the chat comes back keeps the
  // restored position.
  const newest = chat.thread.messages.at(-1)
  const answered = newest && isAnswer(newest) ? newest.id : null
  const shownAnswer = useRef(answered)
  useLayoutEffect(() => {
    if (answered === null || answered === shownAnswer.current) return
    shownAnswer.current = answered
    const region = scroller.current
    const item = region?.querySelector<HTMLElement>(NEWEST)
    if (!region || !item) return
    // Only the conversation scrolls, never the page around it.
    const show = () => {
      const view = region.getBoundingClientRect()
      const box = item.getBoundingClientRect()
      // The boxes are in screen pixels and scrollTop in the chat's own, which its zoom on a big screen draws larger.
      const zoom = view.height / region.offsetHeight
      if (box.height > view.height) region.scrollTop += (box.top - view.top) / zoom
      else if (box.bottom > view.bottom) region.scrollTop += (box.bottom - view.bottom) / zoom
    }
    show()
    // A slow setup card above a short reply can move that reply without resizing it.
    // Follow both until the reader takes control or the next message replaces this one.
    const observer = new ResizeObserver(show)
    observer.observe(item)
    if (item.parentElement) observer.observe(item.parentElement)
    const stop = () => observer.disconnect()
    region.addEventListener('pointerdown', stop, { once: true })
    region.addEventListener('focusin', stop, { once: true })
    region.addEventListener('wheel', stop, { once: true, passive: true })
    region.addEventListener('touchstart', stop, { once: true, passive: true })
    return () => {
      stop()
      region.removeEventListener('pointerdown', stop)
      region.removeEventListener('focusin', stop)
      region.removeEventListener('wheel', stop)
      region.removeEventListener('touchstart', stop)
    }
  }, [answered])

  // New chat can fail on an earlier card well above or below the box. Bring its recovery
  // action to the keyboard. A background save never takes focus while someone is typing.
  useEffect(() => {
    const reason = chat.note?.text
    if (reason !== DRAFTS_FULL && reason !== DRAFT_NOT_SAVED) return
    const selector = reason === DRAFTS_FULL ? '[data-save-recovery="full"] button' : '[data-save-recovery] button'
    const button = scroller.current?.querySelector<HTMLButtonElement>(selector)
    if (!button) return
    button.scrollIntoView({ block: 'center' })
    button.focus({ preventScroll: true })
  }, [chat.note])

  // The region is measured when the window or the conversation changes size, which a new message or a card opening does.
  useLayoutEffect(() => {
    const region = scroller.current
    const content = region?.firstElementChild
    if (!region || !content) return
    const measure = () => setOverflows(region.scrollHeight > region.clientHeight)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(region)
    observer.observe(content)
    return () => observer.disconnect()
  }, [])

  const narrow = useMediaQuery(NARROW)
  const { panel, openPanel, pushPanel, backPanel, closePanel } = chat
  const { planner } = chat
  const plan = planner?.plan
  const reviewing = plan && readyForReview(plan)
  const planTab = reviewing ? 'Review' : 'Plan'
  const splitTab = reviewing ? 'Chat + review' : 'Chat + plan'
  const opened = useRef(false)
  const closed = useRef<{ readonly panel: OpenPanel; readonly lost: boolean } | null>(null)

  const shown = panel?.item ?? null
  const opener = useMemo<PanelOpener>(
    () => ({
      shown,
      open: (item, from) => {
        opened.current = true
        openPanel(item, Math.max(0, openersOf(layout.current, item).indexOf(from)))
      },
      show: (item) => openPanel(item, null),
    }),
    [openPanel, shown],
  )

  // An item opened from inside the panel, or Back to the one before it, moves focus to the new heading, as opening does.
  const push = useCallback(
    (item: PanelItem) => {
      opened.current = true
      pushPanel(item)
    },
    [pushPanel],
  )
  const back = useCallback(() => {
    opened.current = true
    backPanel()
  }, [backPanel])

  // Opening moves focus to the panel's heading. Closing hands it back to what the person pressed to open the panel, if anything.
  useEffect(() => {
    if (opened.current && panel) {
      opened.current = false
      document.getElementById(PANEL_HEADING)?.focus({ preventScroll: true })
    }
    const was = closed.current
    if (!was || panel) return
    closed.current = null
    const box = document.getElementById('planner-box')
    focusAfterClose({ openers: openersOf(layout.current, was.panel.root), from: was.panel.from, lost: was.lost, box })?.focus({ preventScroll: true })
  }, [panel])

  const close = () => {
    if (!panel) return
    const active = document.activeElement
    closed.current = { panel, lost: active === null || active === document.body || Boolean(document.getElementById(PANEL_ID)?.contains(active)) }
    closePanel()
  }

  return (
    <InChat.Provider value>
      <div ref={layout} className={cx(styles['chatLayout'], panel !== null && styles['beside'], panel !== null && isWide(panel.item) && styles['wideSplit'])} data-chat>
        <div className={styles['chat']} inert={(narrow && panel !== null) || undefined}>
          <OpensInPanel.Provider value={opener}>
            {plan ? (
              <div className={styles['planBar']}>
                <h1 tabIndex={-1}>{plan.name}</h1>
                <Segmented
                  label="Planner view"
                  value={panel?.item.kind === 'plan' ? 'plan' : 'chat'}
                  options={[{ value: 'chat', label: 'Chat' }, { value: 'plan', label: narrow ? planTab : splitTab }]}
                  onChange={value => value === 'chat' ? close() : openPanel({ kind: 'plan', id: plan.plan_id }, null)}
                />
              </div>
            ) : <h1 className="visually-hidden" tabIndex={-1}>Planner</h1>}
            <PinnedLine home={home} now={now} />
            {/* While the conversation overflows, its region takes a Tab stop, so the keyboard can scroll it (axe: scrollable-region-focusable). */}
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
            <div ref={scroller} className={styles['chatScroll']} role="region" aria-label="Conversation" tabIndex={overflows ? 0 : undefined} onScroll={(event) => restored.current && scroll.set(event.currentTarget.scrollTop)}>
              <div className={styles['chatIn']}>
                <Thread thread={chat.thread} now={now} page={page} memory={chat.cardMemory} />
              </div>
            </div>
          </OpensInPanel.Provider>
          <div className={styles['chatDock']}>
            <div className={styles['dock']}>
              {toast}
              {box}
              <div className={styles['dockRow']}>
                {plan && planner && !chat.busy && !planner.review ? <DiscardPlan planner={planner} /> : null}
                <button type="button" className={styles['linkButton']} onClick={onNewChat} disabled={chat.savingDrafts}>
                  {chat.savingDrafts ? 'Saving drafts…' : 'New chat'}
                </button>
              </div>
            </div>
          </div>
        </div>
        {panel ? <SidePanel key={panelKey(panel.item)} item={panel.item} back={panel.previous} now={now} narrow={narrow} onClose={close} onBack={back} onOpen={push} /> : null}
      </div>
    </InChat.Provider>
  )
}
