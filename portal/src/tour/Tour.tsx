import { useCallback, useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type Ref, type RefObject } from 'react'
import { flushSync } from 'react-dom'
import { useLocation } from 'react-router'
import type { Me } from '../api/types'
import { useTeamsDrawerWords } from '../shell/TeamsPanel'
import { IconCheck } from '../ui/icons'
import { escapeIsFree } from '../ui/escape'
import { motionAllowed } from '../ui/motion'
import { tourNeedsDrawer, TourDrawerContext, useTourDrawer } from './drawer'
import { changeTour, useKeptTour, type TourProgress } from './kept'
import { keepClear, placeOnPage, PLACES } from './places'
import { lookOf, moveTour, stepNow, type Said, type TourAction } from './progress'
import { CARD_GAP, leastBad, spotFor, type Around, type Box, type Corner, type Size, type View } from './spot'
import { stepsFor, type TourStep } from './steps'
import styles from './Tour.module.css'

export const CARD_ID = 'tour-card'
/** How long a finished step shows its tick. */
const TICK_MS = 900
/** A pause in typing this long means the person has said it. */
const TYPED_MS = 800
/** A page that is still loading looks like one the thing isn't on, so a stand-in is said only once it has been the nearest this long. */
const SETTLED_MS = 600
const RING_GAP = 6
const EDGE = 2

/** Opens the person's tour where they left it, or from the first step when they had finished it. */
export const openTour = (person: Me): void => changeTour(person.id, (now) => moveTour(now, { type: 'open' }, stepsFor(person)))

export function Tour({ person }: { person: Me }) {
  const steps = useMemo(() => stepsFor(person), [person])
  const progress = useKeptTour(person.id)
  const act = useCallback((action: TourAction) => changeTour(person.id, (now) => moveTour(now, action, steps)), [person.id, steps])
  const { pathname } = useLocation()
  const card = useRef<HTMLElement>(null)
  const step = stepNow(steps, progress)
  const stepId = step?.id ?? null
  const [metId, setMetId] = useState<string | null>(null)
  /** The person opened the card where it has no room. */
  const opened = useRef(false)
  const ticked = step !== null && metId === step.id
  const { said, box, corner, fold, away, view, covered } = useFollow(step, pathname, card, opened)
  useStepMet(step, setMetId)
  // In a narrow window the rail is a drawer. While the step points into it, the drawer is open and the ring sits on the item.
  const { drawerMode } = useContext(TourDrawerContext)
  // A step done in a dialog that the rail holds, such as Teams, keeps the drawer until that dialog is shut, or it would take the dialog away.
  useTourDrawer(tourNeedsDrawer(step, drawerMode, ticked && !covered, (place) => placeOnPage(place) !== null, pathname))
  useFoldAgain(card, opened)

  useEffect(() => {
    if (!ticked || covered || stepId === null) return
    const timer = window.setTimeout(() => {
      setMetId(null)
      opened.current = false
      act({ type: 'pass', id: stepId, how: 'done' })
    }, TICK_MS)
    return () => window.clearTimeout(timer)
  }, [ticked, covered, stepId, act])

  // A button the card no longer shows can't hold focus, so focus goes to the card and not to the top of the page.
  useLayoutEffect(() => {
    const on = document.activeElement
    if (on && on !== card.current && card.current?.contains(on) && on.getClientRects().length === 0) card.current.focus()
  }, [fold])

  function press(action: TourAction) {
    opened.current = false
    flushSync(() => {
      setMetId(null)
      act(action)
    })
    // Skip this step goes after the last step, and focus must not go with it.
    if (document.activeElement === document.body) card.current?.focus()
  }

  // Focus goes back to Help and tour, or in a narrow window to the button that opens the menu it is in.
  const leave = useCallback(() => {
    act({ type: 'leave' })
    ;(placeOnPage('help') ?? placeOnPage('menu'))?.focus()
  }, [act])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.isComposing || !escapeIsFree(event, document.querySelector('dialog[open]:modal') !== null)) return
      event.preventDefault()
      const on = document.activeElement
      // Someone who was typing in the page stays there.
      if (on === document.body || card.current?.contains(on)) leave()
      else act({ type: 'leave' })
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [act, leave])

  return (
    <>
      {box && !ticked ? <Ring box={box} /> : null}
      <TourCard
        ref={card}
        steps={steps}
        progress={progress}
        look={said}
        ticked={ticked}
        fold={fold}
        away={away}
        style={placeOf(corner, view)}
        onOpen={(open) => {
          opened.current = open
        }}
        onSkip={() => (step ? press({ type: 'pass', id: step.id, how: ticked ? 'done' : 'skipped' }) : undefined)}
        onAgain={() => press({ type: 'again' })}
        onLeave={leave}
      />
    </>
  )
}

const placeOf = (corner: Corner, view: View): CSSProperties => ({
  ...(corner.endsWith('left') ? { left: view.left + CARD_GAP } : { right: CARD_GAP }),
  ...(corner.startsWith('top') ? { top: view.top + CARD_GAP } : { bottom: view.foot + CARD_GAP }),
})

function Ring({ box }: { box: Box }) {
  const left = Math.max(EDGE, box.left - RING_GAP)
  const top = Math.max(EDGE, box.top - RING_GAP)
  const width = Math.min(document.documentElement.clientWidth - EDGE, box.left + box.width + RING_GAP) - left
  const height = Math.min(window.innerHeight - EDGE, box.top + box.height + RING_GAP) - top
  return width > 0 && height > 0 ? <div className={styles['ring']} data-tour-ring="" aria-hidden="true" style={{ left, top, width, height }} /> : null
}

/** Whole, folded to its one line where it has no room, or opened there by the person. */
type Fold = 'whole' | 'folded' | 'opened'

interface TourCardProps {
  readonly ref?: Ref<HTMLElement>
  readonly steps: readonly TourStep[]
  readonly progress: TourProgress
  readonly look: Said | null
  /** The person has just done this step. */
  readonly ticked: boolean
  readonly fold?: Fold
  /** An open menu leaves no room even for the line, so the card is out of sight until it closes. */
  readonly away?: boolean
  readonly style?: CSSProperties
  readonly onOpen?: (open: boolean) => void
  readonly onSkip: () => void
  readonly onLeave: () => void
  readonly onAgain: () => void
}

function endWords(steps: readonly TourStep[], progress: TourProgress): string {
  const done = steps.filter((step) => progress.passed[step.id] === 'done').length
  const counted = `${done} ${done === 1 ? 'step' : 'steps'}`
  return done === steps.length ? `You did all ${counted}.` : `You did ${counted} and skipped ${steps.length - done}.`
}

function TeamsDestination() {
  const words = useTeamsDrawerWords()
  return words.tour ? <p>{words.tour}</p> : null
}

/** The small card. It draws any step of the table, and no button on it ever ticks one off. */
export function TourCard({ ref, steps, progress, look, ticked, fold = 'whole', away = false, style, onOpen, onSkip, onLeave, onAgain }: TourCardProps) {
  const ids = useId()
  const step = stepNow(steps, progress)
  const markOf = (one: TourStep) => (one !== step ? progress.passed[one.id] : ticked ? 'done' : 'now')
  const settling = step !== null && !ticked && look === null
  return (
    <section
      ref={ref}
      id={CARD_ID}
      className={styles['card']}
      style={style}
      tabIndex={-1}
      aria-labelledby={`${ids}-title`}
      aria-describedby={`${ids}-says`}
      data-tour-card=""
      data-fold={fold}
      data-away={away || undefined}
    >
      <div className={styles['says']} aria-live="polite" aria-atomic="true" aria-busy={settling || undefined}>
        <div className={styles['top']}>
          <span>{step ? `Step ${steps.indexOf(step) + 1} of ${steps.length}` : 'Help and tour'}</span>
          <span className={styles['marks']} aria-hidden="true">
            {steps.map((one) => (
              <i key={one.id} data-mark={markOf(one)}>
                {markOf(one) === 'done' ? <IconCheck size={10} /> : null}
              </i>
            ))}
          </span>
        </div>
        <h2 id={`${ids}-title`}>{step ? step.label : 'That’s the tour'}</h2>
        <div id={`${ids}-says`} className={styles['words']}>
          {step === null ? (
            <>
              <p>{endWords(steps, progress)}</p>
              <p className={styles['why']}>To open it again, press Help and tour, at the foot of the menu.</p>
            </>
          ) : ticked ? (
            <p className={styles['ticked']}>
              <IconCheck size={18} />
              Done
            </p>
          ) : look ? (
            <>
              <p>{look.say}</p>
              {look.place === 'teams' ? <TeamsDestination /> : null}
              {look.why ? <p className={styles['why']}>{look.why}</p> : null}
            </>
          ) : null}
        </div>
      </div>
      <div className={styles['buttons']}>
        {step ? (
          <button type="button" onClick={onSkip}>
            Skip this step
          </button>
        ) : null}
        <button type="button" onClick={onLeave}>
          Leave the tour
        </button>
        <button type="button" onClick={onAgain}>
          Start again
        </button>
        <button type="button" className={styles['less']} onClick={() => onOpen?.(false)}>
          Show less
        </button>
      </div>
      <button type="button" className={styles['more']} onClick={() => onOpen?.(true)}>
        Show more
      </button>
    </section>
  )
}

/** Calls `met` once the person presses, opens or types in the step's own thing, by mouse, touch or keyboard. */
function useStepMet(step: TourStep | null, met: (id: string) => void): void {
  useEffect(() => {
    if (step === null) return
    const { id, done } = step
    const place = PLACES[step.looks[0].place]
    let pause = 0
    function onClick(event: MouseEvent) {
      const pressed = event.target instanceof Element ? (done === 'open' ? event.target.closest('a[href], [data-opens]') : event.target) : null
      if (pressed?.closest(place)) met(id)
    }
    function onInput(event: Event) {
      window.clearTimeout(pause)
      const field = event.target
      if (field instanceof HTMLTextAreaElement && field.closest(place) && field.value.trim() !== '') pause = window.setTimeout(() => met(id), TYPED_MS)
    }
    // Capture, because a press may take the thing off the page before the event gets back up here.
    if (done === 'type') document.addEventListener('input', onInput, true)
    else document.addEventListener('click', onClick, true)
    return () => {
      window.clearTimeout(pause)
      document.removeEventListener('input', onInput, true)
      document.removeEventListener('click', onClick, true)
    }
  }, [step, met])
}

/** A card the person opened where it has no room folds again once they go back to the page, by mouse, touch or keyboard. */
function useFoldAgain(card: RefObject<HTMLElement | null>, opened: RefObject<boolean>): void {
  useEffect(() => {
    const onPage = (event: Event) => {
      if (event.target instanceof Node && !card.current?.contains(event.target)) opened.current = false
    }
    const moves = ['pointerdown', 'focusin', 'wheel', 'touchmove'] as const
    for (const move of moves) document.addEventListener(move, onPage, { capture: true, passive: true })
    return () => {
      for (const move of moves) document.removeEventListener(move, onPage, { capture: true })
    }
  }, [card, opened])
}

interface Seen {
  /** What the card says, or null until the page has settled. */
  readonly said: Said | null
  /** Where the ring goes, or null when there is nothing to point at, or a menu lies over it. */
  readonly box: Box | null
  readonly corner: Corner
  readonly fold: Fold
  readonly away: boolean
  readonly view: View
  /** A dialog, such as the Teams drawer, lies over the card. */
  readonly covered: boolean
}

const boxOf = (element: Element): Box => {
  const { left, top, width, height } = element.getBoundingClientRect()
  return { left: Math.round(left), top: Math.round(top), width: Math.round(width), height: Math.round(height) }
}

function viewNow(): View {
  const rail = placeOnPage('rail-home')?.closest('nav')?.getBoundingClientRect()
  const beside = rail !== undefined && rail.height > rail.width
  // In the chat the Planner's box is docked at the foot of the window, and the card sits above it.
  const dockedBox = document.querySelector(`[data-chat] ${PLACES['planner-box']}`)?.getBoundingClientRect()
  return {
    width: document.documentElement.clientWidth,
    height: window.innerHeight,
    left: beside ? Math.round(rail.right) : 0,
    top: beside || rail === undefined ? 0 : Math.round(rail.bottom),
    foot: dockedBox ? Math.round(window.innerHeight - dockedBox.top) : 0,
  }
}

/** An open menu lies over the thing, so a ring there would be drawn across the menu. */
function underMenu(element: Element, box: Box): boolean {
  return [...document.querySelectorAll('[role="menu"]')].some((menu) => {
    const over = menu.getBoundingClientRect()
    const apart =
      over.right <= box.left - RING_GAP || over.left >= box.left + box.width + RING_GAP || over.bottom <= box.top - RING_GAP || over.top >= box.top + box.height + RING_GAP
    return !apart && !menu.contains(element)
  })
}

const besideMenu = (element: Element | null): boolean => [...document.querySelectorAll('[role="menu"]')].some((menu) => !menu.contains(element))

function bringIntoView(element: Element, view: View): void {
  const { top, bottom, height } = element.getBoundingClientRect()
  if (top >= view.top && bottom <= view.height - view.foot) return
  element.scrollIntoView({ block: height > view.height / 2 ? 'start' : 'center', behavior: motionAllowed() ? 'smooth' : 'auto' })
}

/** The card's size whole and as its one line, whichever it shows. Both are read before the browser paints, so nobody sees it change. */
function sizesOf(card: HTMLElement): { readonly whole: Size; readonly line: Size } {
  const shown = card.dataset['fold']
  const sizeAs = (fold: Fold): Size => {
    card.dataset['fold'] = fold
    return boxOf(card)
  }
  const sizes = { whole: sizeAs('whole'), line: sizeAs('folded') }
  card.dataset['fold'] = shown
  return sizes
}

const START: Seen = { said: null, box: null, corner: 'bottom-right', fold: 'whole', away: false, view: { width: 0, height: 0, left: 0, top: 0, foot: 0 }, covered: false }

/** Follows what the step points at, frame by frame, because a page scrolls, loads and moves its parts without telling anyone. */
function useFollow(step: TourStep | null, pathname: string, card: RefObject<HTMLElement | null>, opened: RefObject<boolean>): Seen {
  const [seen, setSeen] = useState<Seen & { readonly step: TourStep | null }>({ ...START, step })
  const at = useRef<Corner>(START.corner)
  useLayoutEffect(() => {
    let frame = 0
    let last = ''
    let brought: Element | null = null
    let nearest: { readonly say: string; readonly since: number } | null = null
    let measured: { readonly of: string; readonly sizes: ReturnType<typeof sizesOf> } | null = null

    function spotNow(view: View, target: Box | null): Pick<Seen, 'corner' | 'fold' | 'away'> {
      if (!card.current) return { corner: at.current, fold: 'whole', away: false }
      const of = `${card.current.textContent} ${view.width} ${view.height}`
      if (measured?.of !== of) measured = { of, sizes: sizesOf(card.current) }
      const focused = document.querySelector(':focus-visible')
      const around: Around = { clear: keepClear().map(boxOf), target, focused: focused && !card.current.contains(focused) ? boxOf(focused) : null }
      const spot = spotFor(at.current, measured.sizes, view, around)
      if (spot?.folded === false) opened.current = false
      else if (opened.current) return { corner: leastBad(at.current, measured.sizes.whole, view, around), fold: 'opened', away: false }
      return { corner: spot?.corner ?? at.current, fold: spot?.folded === false ? 'whole' : 'folded', away: spot === null }
    }

    function look(now: number) {
      const found = step ? lookOf(step, (place) => placeOnPage(place) !== null, pathname) : null
      if (found?.say !== nearest?.say) nearest = found && { say: found.say, since: now }
      const said = found && (found.itself || (nearest && now - nearest.since >= SETTLED_MS)) ? found : null
      const view = viewNow()
      const element = said?.place ? placeOnPage(said.place) : null
      // Opening a menu can scroll the thing away, so it is brought back once the menu closes.
      if (besideMenu(element)) brought = null
      else if (element && element !== brought) {
        brought = element
        bringIntoView(element, view)
      }
      const box = element ? boxOf(element) : null
      const spot = spotNow(view, box)
      at.current = spot.corner
      const next: Seen = { said, box: element && box && !underMenu(element, box) ? box : null, ...spot, view, covered: document.querySelector('dialog[open]:modal') !== null }
      const key = JSON.stringify(next)
      if (key !== last) {
        last = key
        setSeen({ ...next, step })
      }
    }
    // At once, so the card is drawn again in the frame that shows the scroll, and never lies over a button for one.
    function eachFrame(now: number) {
      flushSync(() => look(now))
      frame = requestAnimationFrame(eachFrame)
    }
    look(performance.now())
    frame = requestAnimationFrame(eachFrame)
    return () => cancelAnimationFrame(frame)
  }, [step, pathname, card, opened])
  return seen.step === step ? seen : { ...seen, said: null, box: null }
}
