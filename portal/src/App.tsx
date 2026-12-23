import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useLocation } from 'react-router'
import { useActAs } from './api/context'
import { isOperator } from './api/me'
import { useMe } from './api/queries'
import { useNow } from './api/ticking'
import { ChatProvider } from './screens/home/ChatProvider'
import { setTeamZone } from './screens/workflows/times'
import { ApprovalColumn } from './shell/ApprovalBanner'
import { AskToBeAdded } from './shell/AskToBeAdded'
import { BackToChat } from './shell/BackToChat'
import { Header } from './shell/Header'
import { PlatformDown, platformIsDown } from './shell/PlatformDown'
import { PRODUCT } from './shell/product'
import { Rail } from './shell/Rail'
import { useRailLayout } from './shell/railLayout'
import { AppRoutes } from './shell/routes'
import { TourDrawerContext } from './tour/drawer'
import { TourProvider } from './tour/TourProvider'
import { ErrorBoundary } from './ui/ErrorBoundary'
import { Toast } from './ui/Toast'
import { hasMovedOn } from './ui/focus'
import { useFromChat } from './ui/fromChat'
import { SoftwareLinksProvider } from './ui/softwareLinks'
import styles from './shell/Shell.module.css'

/**
 * Focus stays where it is on first load, so the skip link stays the first Tab stop. A page whose heading is drawn late leaves focus
 * with someone who has gone elsewhere since they opened it.
 */
function useHeadingFocus(): void {
  const { pathname } = useLocation()
  const previous = useRef<string | null>(null)
  const opened = useRef<{ readonly pathname: string; readonly from: Element | null } | null>(null)
  useEffect(() => {
    if (opened.current?.pathname !== pathname) opened.current = { pathname, from: document.activeElement }
    const { from } = opened.current
    const arrive = (heading: HTMLElement) => {
      document.title = `${heading.textContent.trim()} · ${PRODUCT}`
      const moved = previous.current !== null && previous.current !== pathname
      previous.current = pathname
      if (moved && !heading.hasAttribute('data-page-moves-focus') && !hasMovedOn(from)) heading.focus({ preventScroll: true })
    }
    const main = document.getElementById('main')
    const heading = main?.querySelector<HTMLElement>('h1')
    if (heading) {
      arrive(heading)
      return
    }
    if (!main) return
    const watch = new MutationObserver(() => {
      const drawn = main.querySelector<HTMLElement>('h1')
      if (!drawn) return
      watch.disconnect()
      arrive(drawn)
    })
    watch.observe(main, { childList: true, subtree: true })
    return () => watch.disconnect()
  })
}

function skipToMain(): void {
  const main = document.getElementById('main')
  const target = main?.querySelector<HTMLElement>('h1') ?? main
  target?.focus()
}

/**
 * Choosing or ending Act as makes every earlier answer stale, so nothing one person read is shown for the other. The new person's
 * reads have their own cache keys. When the platform ends Act as, its words show once, and the screens are the real person's.
 */
function ActAsNotice() {
  const { id, refusal, clearRefusal } = useActAs()
  const queryClient = useQueryClient()
  const first = useRef(true)
  useEffect(() => {
    if (first.current) {
      first.current = false
      return
    }
    void queryClient.invalidateQueries({ refetchType: 'none' })
  }, [id, queryClient])
  const message = useMemo(() => (refusal ? { id: refusal.id, text: refusal.words } : null), [refusal])
  return <Toast message={message} onDismiss={clearRefusal} />
}

const WALL_CLOCK = () => new Date()

export function App({ now = WALL_CLOCK }: { now?: () => Date }) {
  const me = useMe()
  // Here, not in an effect, so the pages below render their times in the zone from the start.
  setTeamZone(me.data?.time_zone)
  const at = useNow(now)
  const { pathname } = useLocation()
  const fromChat = useFromChat()
  const [collapsed, setCollapsed] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)
  const { mode, canCollapse } = useRailLayout(collapsed)
  const drawer = mode === 'drawer'
  // The tour may hold the drawer open while a step points at one of its items. It asks here, and never presses the menu button.
  const [tourWants, setTourWants] = useState(false)
  const tourDrawer = useMemo(() => ({ drawerMode: drawer, request: setTourWants }), [drawer])
  useHeadingFocus()

  const ready = me.data !== undefined && me.data.on_list !== false
  let content
  if (me.isPending) content = <p className="muted" role="status">Loading</p>
  else if (me.isError && platformIsDown(me.error)) content = <PlatformDown onRetry={() => void me.refetch()} />
  else if (me.data?.on_list === false) content = <AskToBeAdded display={me.data.display} />
  else content = <AppRoutes context={{ name: me.data?.display ?? null, now: at, operator: isOperator(me.data) }} />

  return (
    <ChatProvider discovery={isOperator(me.data) && me.data?.planner_discovery === true} recoverDrafts={isOperator(me.data)}>
      <TourDrawerContext.Provider value={tourDrawer}>
      <TourProvider person={me.data ?? null}>
        <button type="button" className={styles['skip']} onClick={skipToMain}>
          Skip to main content
        </button>
        <div className={styles['shell']} data-rail={mode}>
          <Rail person={me.data ?? null} mode={mode} open={menuOpen && drawer} pointedAt={tourWants && drawer} focusBack={() => menuButton.current?.focus()} onClose={() => setMenuOpen(false)} />
          <div className={styles['maincol']}>
            <Header ref={menuButton} drawer={drawer} canCollapse={canCollapse} collapsed={collapsed} onCollapse={() => setCollapsed((value) => !value)} onMenu={() => setMenuOpen(true)} />
            <ApprovalColumn now={at}>
              <main id="main" tabIndex={-1} className={styles['sheet']}>
                <div className={styles['wrap']}>
                  {fromChat ? <BackToChat /> : null}
                  <ErrorBoundary resetKey={pathname}>{ready ? <SoftwareLinksProvider>{content}</SoftwareLinksProvider> : content}</ErrorBoundary>
                </div>
              </main>
            </ApprovalColumn>
          </div>
        </div>
        <ActAsNotice />
      </TourProvider>
      </TourDrawerContext.Provider>
    </ChatProvider>
  )
}
