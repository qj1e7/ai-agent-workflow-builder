import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type MouseEvent } from 'react'
import { useNavigate } from 'react-router'
import { useActAs, useSession } from '../api/context'
import { isOperator } from '../api/me'
import { useDevUsers } from '../api/queries'
import { rolesLabel } from '../api/labels'
import { usePeopleList } from '../api/settingsQueries'
import type { DevUser, Me, PersonOut, Role } from '../api/types'
import type { DevSession, OidcSession } from '../api/session'
import { WHAT_IT_CAN_DO_PATH } from '../screens/agents/agents'
import { focusAfter } from '../ui/ActionMenu'
import { tourMark } from '../tour/mark'
import { cx } from '../ui/cx'
import { IconChevronDown } from '../ui/icons'
import { personTone } from '../ui/personTone'
import styles from './PersonChip.module.css'

export const SIGN_OUT_FAILED_WORDS = 'Sign-out did not finish. Try again.'

/** The open menu takes Escape for itself, so the page under it, such as the Software notice, keeps what it shows. */
export function menuTakesEscape(event: Pick<KeyboardEvent, 'key' | 'preventDefault'>, open: boolean): boolean {
  if (event.key !== 'Escape' || !open) return false
  event.preventDefault()
  return true
}

function Initial({ name }: { name: string }) {
  const tone = personTone(name)
  return (
    <span className={styles['initial']} style={{ background: tone.bg, color: tone.ink }} aria-hidden="true">
      {name.charAt(0)}
    </span>
  )
}

/** "Operator", or "Operator, n8n access": what the person may do, as the line under their name. */
function rolesOf(person: Me): string {
  return `${rolesLabel(person.roles) || 'No role'}${person.n8n_access === true ? ', n8n access' : ''}`
}

/** "Alice, Operator", or "Alice, Operator, n8n access", as the sketch's top bar names the person. */
function titleOf(person: Me): string {
  return `${person.display}, ${rolesOf(person)}`
}

/** The person's button on two lines, as Direction B draws it: "Alice" over "Operator", or "Alice" over "acting as Bob, Approver". */
export function chipLines(person: Me): readonly [name: string, roles: string] {
  const real = person.real_person
  return real ? [real.display, `acting as ${titleOf(person)}`] : [person.display, rolesOf(person)]
}

/** What the round initial is called: "Alice, acting as Bob, Approver" while Alice acts as Bob. */
export function chipName(person: Me): string {
  return chipLines(person).join(', ')
}

/** The roles on the People list, as the words the menu shows beside a name. */
export function listedRoles(person: Pick<PersonOut, 'operator' | 'approver' | 'admin'>): string {
  const roles: Role[] = []
  if (person.operator) roles.push('operator')
  if (person.approver) roles.push('approver')
  if (person.admin) roles.push('admin')
  return rolesLabel(roles) || 'No role'
}

/** The heading of a local sign-in's list of demo users, and the start of each one's name for a screen reader. */
export const SWITCH_TO = 'Switch to'

// Safari does not focus a button on click, so a press on "Sign out" blurs with no related target. Only a move to a real element elsewhere counts as leaving.
export function focusMovedOutside(root: Pick<Node, 'contains'> | null, next: EventTarget | null): boolean {
  return next !== null && !root?.contains(next as Node)
}

export function PersonChip({ person }: { person: Me }) {
  const session = useSession()
  return <SignOutChip person={person} session={session.kind === 'oidc' ? session : null} dev={session.kind === 'dev' ? session : null} />
}

interface PanelProps {
  readonly id: string
  readonly person: Me
  /** The People list, once read. Only an Admin's menu reads it. */
  readonly people: readonly Pick<PersonOut, 'id' | 'display' | 'operator' | 'approver' | 'admin'>[] | null
  readonly failed: boolean
  readonly onActAs: (id: string | null) => void
  /** What it can do, for an Operator only. */
  readonly onWhatItCanDo: (() => void) | null
  readonly onSignOut: (() => void) | null
  /** Local sign-in only: the demo users to switch to, once read. Real sign-in has Sign out instead. */
  readonly switchTo?: readonly DevUser[] | null
  readonly onSwitch?: ((id: string) => void) | null
}

/**
 * The person menu: who you are, What it can do for an Operator, Act as for an Admin, then Sign out. Help and tour is at the rail's
 * foot (ADR 0081). My notifications joins when it is built. A local sign-in has no Sign out, so it ends with Switch to: the other
 * demo users, each signed in as themselves. Act as can't stand in for that, since some things only the person themselves may do,
 * such as setting their own n8n password (ADR 0069, section 5).
 */
export function PersonMenu({ id, person, people, failed, onActAs, onWhatItCanDo, onSignOut, switchTo = null, onSwitch }: PanelProps) {
  const groupLabel = `${id}-act-as`
  const switchLabel = `${id}-switch-to`
  const me = person.real_person?.id ?? person.id
  const switchable = (switchTo ?? []).filter((one) => one.id !== me)
  const acting = person.real_person != null
  const others = (people ?? []).filter((one) => one.id !== person.id)
  return (
    <div id={id} className={styles['panel']} role="menu" tabIndex={-1} aria-label="You">
      <div className={styles['head']} role="none">
        <Initial name={person.display} />
        <span className={styles['headText']}>
          <b>{person.display}</b>
          <span className={styles['small']}>{rolesLabel(person.roles) || 'No role'}</span>
          {person.real_person ? <span className={styles['small']}>{`${person.real_person.display}, acting as ${person.display}`}</span> : null}
        </span>
      </div>
      {onWhatItCanDo ? (
        <>
          <span className={styles['sep']} role="separator" />
          <button type="button" role="menuitem" className={styles['item']} onClick={onWhatItCanDo} {...tourMark('what-it-can-do')}>
            What it can do
          </button>
        </>
      ) : null}
      {person.can_act_as === true ? (
        <>
          <span className={styles['sep']} role="separator" />
          <div role="group" aria-labelledby={groupLabel}>
            <p className={styles['section']} id={groupLabel}>
              Act as
            </p>
            {acting ? (
              <button type="button" role="menuitem" className={styles['item']} onClick={() => onActAs(null)}>
                Back to me
              </button>
            ) : (
              others.map((one) => (
                <button key={one.id} type="button" role="menuitem" aria-label={`${one.display}, ${listedRoles(one)}`} className={styles['item']} onClick={() => onActAs(one.id)}>
                  <span className={styles['itemName']}>{one.display}</span>
                  <span className="visually-hidden">, </span>
                  <span className={styles['small']}>{listedRoles(one)}</span>
                </button>
              ))
            )}
          </div>
        </>
      ) : null}
      {onSwitch && switchable.length > 0 ? (
        <>
          <span className={styles['sep']} role="separator" />
          <div role="group" aria-labelledby={switchLabel} data-switch-to>
            <p className={styles['section']} id={switchLabel}>
              {SWITCH_TO}
            </p>
            {switchable.map((one) => (
              <button key={one.id} type="button" role="menuitem" aria-label={`${SWITCH_TO} ${one.display}, ${rolesLabel(one.roles) || 'No role'}`} className={styles['item']} onClick={() => onSwitch(one.id)}>
                <span className={styles['itemName']}>{one.display}</span>
                <span className="visually-hidden">, </span>
                <span className={styles['small']}>{rolesLabel(one.roles) || 'No role'}</span>
              </button>
            ))}
          </div>
        </>
      ) : null}
      {onSignOut ? (
        <>
          <span className={styles['sep']} role="separator" />
          <button type="button" role="menuitem" className={styles['item']} onClick={onSignOut}>
            Sign out
          </button>
        </>
      ) : null}
      {failed ? (
        <p className={styles['failed']} role="alert">
          {SIGN_OUT_FAILED_WORDS}
        </p>
      ) : null}
    </div>
  )
}

/** The person at the rail's foot, as a button that opens a menu. Real sign-in adds Sign out, and a local one Switch to. An Admin on a test environment adds Act as. */
function SignOutChip({ person, session, dev }: { person: Me; session: OidcSession | null; dev: DevSession | null }) {
  const [open, setOpen] = useState(false)
  const [failed, setFailed] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const panelId = useId()
  const act = useActAs()
  const navigate = useNavigate()
  const canActAs = person.can_act_as === true
  // Only an Admin's menu reads the People list, and only while the menu is open.
  const people = usePeopleList({ staleTime: 30_000, enabled: open && canActAs && person.real_person == null })
  const demoUsers = useDevUsers(open && dev !== null)

  // The People list goes above Sign out, so until it is read the first entry isn't there yet.
  const firstToCome = canActAs && person.real_person == null && !isOperator(person) && people.isPending

  useEffect(() => {
    if (!open) return
    const menu = root.current?.querySelector<HTMLElement>('[role="menu"]')
    // The list arriving later never pulls focus away from an item the person already reached.
    if (menu !== document.activeElement && menu?.contains(document.activeElement)) return
    ;((firstToCome ? null : menu?.querySelector<HTMLElement>('[role="menuitem"]')) ?? menu)?.focus()
  }, [open, firstToCome])

  // In the menu drawer the menu covers the drawer above the person, so it never half covers a link or the person's own button.
  // It reads how far up the person sits. Beside the rail this is unused.
  useLayoutEffect(() => {
    const frame = root.current?.closest('dialog')
    if (!open || !frame || !button.current) return
    const above = frame.getBoundingClientRect().bottom - button.current.getBoundingClientRect().top
    root.current?.style.setProperty('--above', `${String(Math.round(above))}px`)
  }, [open])

  useEffect(() => {
    if (!open) return
    function closeOnOutsidePress(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', closeOnOutsidePress)
    return () => document.removeEventListener('pointerdown', closeOnOutsidePress)
  }, [open])

  function onKeyDown(event: KeyboardEvent) {
    if (menuTakesEscape(event, open)) {
      setOpen(false)
      button.current?.focus()
      return
    }
    if (!open || !['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    const items = [...(root.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])]
    if (items.length === 0) return
    event.preventDefault()
    const at = items.indexOf(document.activeElement as HTMLElement)
    const key = event.key as 'ArrowDown' | 'ArrowUp' | 'Home' | 'End'
    // With focus still on the menu itself, up goes to the last entry, and down to the first.
    items[focusAfter(at < 0 && key === 'ArrowUp' ? 'End' : key, at, items.length)]?.focus()
  }

  /** In the menu drawer, a press on the menu's empty space above its entries closes it, as a press outside it would. */
  function closeOnEmptySpace(event: MouseEvent) {
    if (event.target instanceof Element && event.target.matches('[role="menu"]') && event.target.closest('[data-rail="drawer"]')) setOpen(false)
  }

  function signOut() {
    setFailed(false)
    session?.signOut().catch(() => setFailed(true))
  }

  function openWhatItCanDo() {
    setOpen(false)
    void navigate(WHAT_IT_CAN_DO_PATH)
  }

  /** Signs in locally as another demo user: any Act as ends first, since it was the last person's, and the page goes Home. */
  function switchTo(id: string) {
    setOpen(false)
    button.current?.focus()
    act.choose(null)
    dev?.choose(id)
    void navigate('/')
  }

  function chooseActAs(id: string | null) {
    setOpen(false)
    button.current?.focus()
    act.choose(id)
    // Home, as in the sketch: the page you were on may not be one the other person can open.
    void navigate('/')
  }

  return (
    <div
      ref={root}
      role="presentation"
      className={styles['root']}
      onKeyDown={onKeyDown}
      onClick={closeOnEmptySpace}
      onBlur={(event) => {
        if (focusMovedOutside(root.current, event.relatedTarget)) setOpen(false)
      }}
    >
      <button
        ref={button}
        type="button"
        className={cx(styles['chip'], styles['trigger'], person.real_person != null && styles['acting'])}
        title={chipName(person)}
        aria-label={chipName(person)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen((value) => !value)}
        {...tourMark('person-menu')}
      >
        <Initial name={person.display} />
        {/* Shown on two lines beside the initial. The button's name reads them as one, "Alice, Operator", and so does its text. */}
        <span className={styles['who']} aria-hidden="true">
          <span className={styles['whoName']}>{chipLines(person)[0]}</span>
          <span className="visually-hidden">, </span>
          <span className={styles['whoRoles']}>{chipLines(person)[1]}</span>
        </span>
        <IconChevronDown size={17} className={styles['chevron']} />
      </button>
      {open ? <PersonMenu id={panelId} person={person} people={people.data ?? null} failed={failed} onActAs={chooseActAs} onWhatItCanDo={isOperator(person) ? openWhatItCanDo : null} onSignOut={session ? signOut : null} switchTo={demoUsers.data ?? null} onSwitch={dev ? switchTo : null} /> : null}
    </div>
  )
}
