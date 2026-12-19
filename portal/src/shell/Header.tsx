import { forwardRef, type MouseEvent } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { tourMark } from '../tour/mark'
import { openedFrom } from '../ui/fromList'
import { IconChevronRight } from '../ui/icons'
import { Link } from '../ui/Link'
import { CollapseIcon, MenuIcon } from './icons'
import { PAGES, headerTitle, upFrom } from './routes'
import styles from './Header.module.css'

interface HeaderProps {
  readonly drawer: boolean
  readonly canCollapse: boolean
  readonly collapsed: boolean
  readonly onCollapse: () => void
  readonly onMenu: () => void
}

/**
 * The slim header (ADR 0081): the page's name, and for a page under Workflows, Activity or Approvals a link one level up, as
 * Direction B draws it: "Workflows > Weekly release check". A page opened from its list goes back in the history, so the list is
 * as it was left. The header also holds the buttons that fold the rail in a wide window and open it in a narrow one.
 */
export const Header = forwardRef<HTMLButtonElement, HeaderProps>(function Header({ drawer, canCollapse, collapsed, onCollapse, onMenu }, menuButton) {
  const location = useLocation()
  const navigate = useNavigate()
  const from = openedFrom(location.state)
  const up = upFrom(location.pathname, from)
  const title = headerTitle(location.pathname)

  function goUp(event: MouseEvent) {
    if (up === null || from !== up) return
    event.preventDefault()
    void navigate(-1)
  }

  return (
    <header className={styles['header']}>
      {drawer ? (
        <button ref={menuButton} type="button" className={styles['icon']} aria-label="Open the menu" aria-haspopup="dialog" data-tour-clear="" onClick={onMenu} {...tourMark('menu')}>
          <MenuIcon size={20} />
        </button>
      ) : null}
      {canCollapse ? (
        <button type="button" className={styles['icon']} aria-label={collapsed ? 'Show the menu labels' : 'Hide the menu labels'} aria-pressed={collapsed} onClick={onCollapse}>
          <CollapseIcon size={20} />
        </button>
      ) : null}
      {canCollapse ? <span className={styles['divider']} aria-hidden="true" /> : null}
      <nav className={styles['crumb']} aria-label="Where you are">
        {up ? (
          <>
            <Link to={PAGES[up].path} className={styles['up']} onClick={goUp}>
              {PAGES[up].railLabel}
            </Link>
            <IconChevronRight size={14} className={styles['sep']} />
          </>
        ) : null}
        <span className={styles['title']} aria-current="page">
          {title}
        </span>
      </nav>
    </header>
  )
})
