import { useEffect, useRef } from 'react'
import { Link, useLocation } from 'react-router'
import { useHome } from '../api/homeQueries'
import { notOnTheList } from '../api/me'
import { useJiraBrowseUrl } from '../api/ticketLinks'
import type { Me } from '../api/types'
import { approvalsTotal, needsTotal } from '../screens/home/home'
import { tourMark } from '../tour/mark'
import { useOpenedFrom } from '../ui/fromList'
import { PersonChip } from './PersonChip'
import { PRODUCT } from './product'
import type { RailMode } from './railLayout'
import { PAGES, railCountFor, railCurrent, railNameFor, RAIL_PAGE_IDS, type PageId } from './routes'
import { TeamsButton } from './TeamsPanel'
import styles from './Rail.module.css'

export const JIRA_TITLE = 'Jira, practice copy'

const under = (pathname: string, base: string) => pathname === base || pathname.startsWith(`${base}/`)

/** Which of the rail's counts is amber while something waits, and which is red while anything needs the person. */
const COUNT_TONE: Partial<Record<PageId, 'alert' | 'wait'>> = { home: 'alert', approvals: 'wait' }

interface RailLinkProps {
  readonly id: PageId
  readonly current: boolean
  readonly count?: number | null
  readonly label?: string
  readonly name?: string | undefined
  readonly onOpen?: (() => void) | undefined
}

/** One way out of the rail, drawn the same for a page, the practice Jira and Settings. */
function RailLink({ id, current, count, label, name, onOpen }: RailLinkProps) {
  const { path, railLabel, icon: Icon } = PAGES[id]
  return (
    <Link to={path} aria-current={current ? 'page' : undefined} className={styles['item']} onClick={onOpen} aria-label={name} title={name ?? label ?? railLabel} {...tourMark(`rail-${id}`)}>
      <Icon size={22} />
      <span className={styles['label']}>{label ?? railLabel}</span>
      {count ? (
        <span className={styles['count']} data-tone={COUNT_TONE[id]} aria-hidden="true">
          {count}
        </span>
      ) : null}
    </Link>
  )
}

interface RailProps {
  readonly person: Me | null
  readonly mode: RailMode
  /** In the drawer: whether it is open over the page. */
  readonly open: boolean
  readonly onClose: () => void
}

/**
 * The rail (ADR 0081): Home, Workflows, Activity and Approvals, then Teams, the practice Jira, Settings and the person at its foot.
 * A column on the left, with its labels or with icons only. In a narrow window it is a drawer, a modal dialog the header's menu
 * button opens. Home's count is the Needs you count and Approvals' is what waits for the person, both read from Home's one list.
 */
export function Rail({ person, mode, open, onClose }: RailProps) {
  const onList = person !== null && !notOnTheList(person)
  const home = useHome({ enabled: onList })
  // With a real Jira configured, ticket keys link there and the practice page has nothing to add.
  const practiceJira = useJiraBrowseUrl() === null
  const { pathname } = useLocation()
  const current = railCurrent(pathname, useOpenedFrom())
  const counts = { needs: home.data ? needsTotal(home.data) : undefined, approvals: home.data ? approvalsTotal(home.data) : undefined }
  const dialog = useRef<HTMLDialogElement>(null)
  const drawer = mode === 'drawer'

  useEffect(() => {
    const node = dialog.current
    if (!node) return
    if (open && !node.open) node.showModal()
    if (!open && node.open) node.close()
  }, [open, drawer])

  useEffect(() => {
    const node = dialog.current
    if (!node) return
    // A press on the dialog itself is outside the menu. A choice in the person's menu, such as Help and tour, leaves the drawer too.
    const outside = (event: Event) => {
      if (event.target === node) onClose()
      // After the item's own handler has run, which the menu closing first would stop.
      else if (event.target instanceof Element && event.target.closest('[role="menuitem"]')) setTimeout(onClose, 0)
    }
    node.addEventListener('click', outside)
    return () => node.removeEventListener('click', outside)
  }, [drawer, onClose])

  const nav = (
    <nav className={styles['rail']} aria-label="Browse" data-rail={mode}>
      <span className={styles['logo']}>
        <span className={styles['mark']} role="img" aria-label={PRODUCT}>
          AI
        </span>
        <span className={styles['name']} aria-hidden="true">
          Workflow Builder
        </span>
      </span>
      <ul className={styles['items']}>
        {RAIL_PAGE_IDS.map((id) => {
          const count = railCountFor(id, counts)
          return (
            <li key={id}>
              <RailLink id={id} current={current === id} count={count} name={railNameFor(id, count)} onOpen={onClose} />
            </li>
          )
        })}
      </ul>
      <div className={styles['foot']}>
        {/* Teams' badge polls runs and Teams messages, and the practice Jira reads tickets: the platform refuses both to someone not on the People list. */}
        {onList ? <TeamsButton person={person} className={styles['item']} labelClassName={styles['label']} countClassName={styles['count']} /> : null}
        {onList && practiceJira ? <RailLink id="jira" current={under(pathname, PAGES.jira.path)} label="Jira" name={JIRA_TITLE} onOpen={onClose} /> : null}
        <RailLink id="settings" current={under(pathname, PAGES.settings.path)} name="Settings" onOpen={onClose} />
        {person ? <PersonChip person={person} /> : null}
      </div>
    </nav>
  )

  if (!drawer) return nav
  return (
    <dialog
      ref={dialog}
      className={styles['drawer']}
      aria-label={`${PRODUCT} menu`}
      onClose={onClose}
    >
      {nav}
    </dialog>
  )
}
