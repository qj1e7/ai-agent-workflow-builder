import { useEffect, useRef } from 'react'
import { Link, useLocation } from 'react-router'
import { useUseCases } from '../api/queries'
import { useHome } from '../api/homeQueries'
import { notOnTheList } from '../api/me'
import { useJiraBrowseUrl } from '../api/ticketLinks'
import type { Me } from '../api/types'
import { approvalsTotal, needsTotal } from '../screens/home/home'
import { tourMark } from '../tour/mark'
import { useStartTour } from '../tour/TourProvider'
import { useOpenedFrom } from '../ui/fromList'
import { BrandMark, HelpIcon, WorkflowsIcon } from './icons'
import { PersonChip } from './PersonChip'
import { PRODUCT } from './product'
import { recentWorkflows } from './recentWorkflows'
import type { RailMode } from './railLayout'
import { PAGES, railCountFor, railCurrent, railNameFor, RAIL_PAGE_IDS, type PageId } from './routes'
import { TeamsButton } from './TeamsPanel'
import styles from './Rail.module.css'

export const JIRA_TITLE = 'Jira, practice copy'

const under = (pathname: string, base: string) => pathname === base || pathname.startsWith(`${base}/`)

/** Which of the rail's counts is amber while a yes waits. The others are grey, as Direction B draws them. */
const COUNT_TONE: Partial<Record<PageId, 'wait'>> = { approvals: 'wait' }

interface RailLinkProps {
  readonly id: PageId
  /** 'page' on the item's own page. 'true' on a page under it that another rail link names as the page, so only one link says "page". */
  readonly current: 'page' | 'true' | undefined
  readonly count?: number | null
  readonly label?: string
  readonly name?: string | undefined
  readonly onOpen?: (() => void) | undefined
}

/** One way out of the rail, drawn the same for a page, the practice Jira and Settings. */
function RailLink({ id, current, count, label, name, onOpen }: RailLinkProps) {
  const { path, railLabel, icon: Icon } = PAGES[id]
  return (
    <Link to={path} aria-current={current} className={styles['item']} onClick={onOpen} aria-label={name} title={name ?? label ?? railLabel} {...tourMark(`rail-${id}`)}>
      <Icon size={19} />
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
  /** In the drawer: the tour holds it open to point at an item. It is then no modal, so the tour's card stays in reach. */
  readonly pointedAt?: boolean
  /** Where focus goes when the drawer the tour held open closes with focus inside it. A modal sends it back by itself. */
  readonly focusBack?: () => void
  readonly onClose: () => void
}

/** Help and tour at the rail's foot, its one way in. Choosing it in the menu drawer closes the drawer, and the tour opens it again where a step points into it. */
function HelpAndTour({ onOpen }: { readonly onOpen: () => void }) {
  const openTour = useStartTour()
  if (openTour === null) return null
  return (
    <button
      type="button"
      className={styles['item']}
      title="Help and tour"
      onClick={() => {
        onOpen()
        openTour()
      }}
      {...tourMark('help')}
    >
      <HelpIcon size={19} />
      <span className={styles['label']}>Help and tour</span>
    </button>
  )
}

/**
 * The rail (ADR 0081): Home, Workflows, Activity and Approvals, Recent workflows, then Teams, the practice Jira, Settings, Help and
 * tour, and the person at its foot.
 * A column on the left, with its labels or with icons only. In a narrow window it is a drawer, a modal dialog the header's menu
 * button opens. Home's count is the Needs you count and Approvals' is what waits for the person, both read from Home's one list.
 */
export function Rail({ person, mode, open, pointedAt = false, focusBack, onClose }: RailProps) {
  const onList = person !== null && !notOnTheList(person)
  const home = useHome({ enabled: onList })
  // Only while the platform serves its practice Jira (it says so on /me). With a real Jira, ticket keys link there and the
  // practice page has nothing to add.
  const browseUrl = useJiraBrowseUrl()
  const practiceJira = person?.practice_jira === true && browseUrl === null
  const { pathname } = useLocation()
  const current = railCurrent(pathname, useOpenedFrom())
  const useCases = useUseCases({ enabled: onList })
  const recent = recentWorkflows(useCases.data ?? [])
  const recentPath = (id: string) => `${PAGES.workflows.path}/${encodeURIComponent(id)}`
  const recentHere = recent.some((one) => recentPath(one.id) === pathname)
  const counts = { needs: home.data ? needsTotal(home.data) : undefined, approvals: home.data ? approvalsTotal(home.data) : undefined }
  const dialog = useRef<HTMLDialogElement>(null)
  const drawer = mode === 'drawer'

  // Open by the person's press is a modal. Open for the tour it is not, or the dialog would shut the tour's card out.
  const shown = open || pointedAt
  const modal = open
  const was = useRef<'modal' | 'plain' | null>(null)
  useEffect(() => {
    const node = dialog.current
    if (!node) return
    const how = shown ? (modal ? 'modal' : 'plain') : null
    if (how === was.current && node.open === (how !== null)) return
    if (node.open) {
      const keptFocus = was.current === 'plain' && node.contains(document.activeElement)
      node.close()
      if (keptFocus && how === null) focusBack?.()
    }
    if (how === 'modal') node.showModal()
    else if (how === 'plain') {
      // Opening a dialog moves focus to its first item. For the tour's drawer focus stays where the person had it.
      const before = document.activeElement
      node.show()
      const now = document.activeElement
      if (now instanceof HTMLElement && node.contains(now) && !node.contains(before)) {
        if (before instanceof HTMLElement && before !== document.body) before.focus({ preventScroll: true })
        else now.blur()
      }
    }
    was.current = how
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, modal, drawer])

  useEffect(() => {
    const node = dialog.current
    if (!node) return
    // A press on the dialog itself is outside the menu. A choice in the person's menu, such as What it can do, leaves the drawer too.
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
          <BrandMark />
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
              <RailLink id={id} current={current !== id ? undefined : recentHere ? 'true' : 'page'} count={count} name={railNameFor(id, count)} onOpen={onClose} />
            </li>
          )
        })}
      </ul>
      {recent.length > 0 ? (
        <section className={styles['recent']} aria-labelledby="rail-recent">
          <h2 id="rail-recent" className={styles['eyebrow']}>
            Recent workflows
          </h2>
          <ul>
            {recent.map((one) => {
              const path = recentPath(one.id)
              return (
                <li key={one.id}>
                  <Link to={path} aria-current={pathname === path ? 'page' : undefined} className={styles['recentLink']} title={one.name} onClick={onClose}>
                    <WorkflowsIcon size={15} className={styles['recentIcon']} />
                    <span className={styles['recentName']}>{one.name}</span>
                  </Link>
                </li>
              )
            })}
          </ul>
        </section>
      ) : null}
      <div className={styles['foot']}>
        <div className={styles['footItems']}>
        {/* Teams' badge polls runs and Teams messages, and the practice Jira reads tickets: the platform refuses both to someone not on the People list. */}
        {onList ? <TeamsButton person={person} className={styles['item']} labelClassName={styles['label']} countClassName={styles['count']} /> : null}
        {onList && practiceJira ? <RailLink id="jira" current={under(pathname, PAGES.jira.path) ? 'page' : undefined} label="Jira" name={JIRA_TITLE} onOpen={onClose} /> : null}
        <RailLink id="settings" current={under(pathname, PAGES.settings.path) ? 'page' : undefined} name="Settings" onOpen={onClose} />
        <HelpAndTour onOpen={onClose} />
        </div>
        {person ? (
          <div className={styles['person']}>
            <PersonChip person={person} />
          </div>
        ) : null}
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
