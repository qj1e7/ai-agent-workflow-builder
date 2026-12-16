import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type CSSProperties, type ReactNode, type Ref, type RefObject } from 'react'
import { flushSync } from 'react-dom'
import { useLocation } from 'react-router'
import type { Me } from '../api/types'
import { IconCheck } from '../ui/icons'
import { motionAllowed } from '../ui/motion'
import { decisionOnPage, placeOnPage, PLACES } from './places'
import { stepsFor, type TourStep } from './steps'
import { CARD_GAP, cornerFor, FRESH, lookOf, moveTour, parseTour, stepNow, type Box, type Corner, type Said, type TourAction, type TourProgress, type View } from './progress'
import styles from './Tour.module.css'

const CARD_ID = 'tour-card'
/** How long a finished step shows its tick. */
const TICK_MS = 900
/** A pause in typing this long means the person has said it. */
const TYPED_MS = 800
/** A stand-in is said only once the thing has been missing this long, so a page that is still loading never sends anyone away. */
const MISSING_MS = 600
const RING_GAP = 6
const EDGE = 2

interface Tour {
  readonly steps: readonly TourStep[]
  readonly progress: TourProgress
  readonly act: (action: TourAction) => void
}

const TourContext = createContext<Tour>({ steps: [], progress: FRESH, act: () => undefined })

/** One record for each person who uses this device, on the device only. */
const keyOf = (personId: string) => `portal.tour.${personId}`

function readTour(personId: string): TourProgress {
  try {
    return parseTour(window.localStorage.getItem(keyOf(personId)))
  } catch {
    return FRESH
  }
}

function keepTour(personId: string, progress: TourProgress): void {
  try {
    window.localStorage.setItem(keyOf(personId), JSON.stringify(progress))
  } catch {
    // The tour still works until the tab closes when storage is blocked.
  }
}

/** Keeps each person's own place, so someone an Admin acts as starts a tour of their own. */
export function TourProvider({ person, children }: { person: Me | null; children: ReactNode }) {
  const id = person?.id ?? null
  const steps = useMemo(() => stepsFor(person), [person])
  const before = useMemo(() => (id === null ? FRESH : readTour(id)), [id])
  const [changed, setChanged] = useState<Readonly<Record<string, TourProgress>>>({})
  const progress = (id === null ? undefined : changed[id]) ?? before
  const act = useCallback(
    (action: TourAction) => {
      if (id !== null) setChanged((all) => ({ ...all, [id]: moveTour(all[id] ?? before, action, steps) }))
    },
    [id, before, steps],
  )
  useEffect(() => {
    const mine = id === null ? undefined : changed[id]
    if (id !== null && mine) keepTour(id, mine)
  }, [id, changed])
  const value = useMemo(() => ({ steps, progress, act }), [steps, progress, act])
  return <TourContext.Provider value={value}>{children}</TourContext.Provider>
}

/** Opens the person's tour where they left it and moves focus to its card, or null when there is no step for them. */
export function useOpenTour(): (() => void) | null {
  const { steps, act } = useContext(TourContext)
  if (steps.length === 0) return null
  return () => {
    flushSync(() => act({ type: 'open' }))
    document.getElementById(CARD_ID)?.focus()
  }
}

export function Tour() {
  const { steps, progress, act } = useContext(TourContext)
  return progress.open && steps.length > 0 ? <OpenTour steps={steps} progress={progress} act={act} /> : null
}

function OpenTour({ steps, progress, act }: Tour) {
  const { pathname } = useLocation()
  const card = useRef<HTMLElement>(null)
  const step = stepNow(steps, progress)
  const [metId, setMetId] = useState<string | null>(null)
  const ticked = step !== null && metId === step.id
  const { said, box, corner, view, covered } = useFollow(step, pathname, card)
  useStepMet(step, setMetId)

  const stepId = step?.id ?? null
  useEffect(() => {
    if (!ticked || covered || stepId === null) return
    const timer = window.setTimeout(() => {
      setMetId(null)
      act({ type: 'pass', id: stepId, how: 'done' })
    }, TICK_MS)
    return () => window.clearTimeout(timer)
  }, [ticked, covered, stepId, act])

  function press(action: TourAction) {
    flushSync(() => {
      setMetId(null)
      act(action)
    })
    // Skip this step goes after the last step, and focus must not go with it.
    if (document.activeElement === document.body) card.current?.focus()
  }

  return (
    <>
      {box && !ticked ? <Ring box={box} /> : null}
      <TourCard
        ref={card}
        steps={steps}
        progress={progress}
        look={said}
        ticked={ticked}
        style={placeOf(corner, view)}
        onSkip={() => (step ? press({ type: 'pass', id: step.id, how: ticked ? 'done' : 'skipped' }) : undefined)}
        onAgain={() => press({ type: 'again' })}
        onLeave={() => {
          act({ type: 'leave' })
          placeOnPage('person-menu')?.focus()
        }}
      />
    </>
  )
}

const placeOf = (corner: Corner, view: View): CSSProperties => ({
  ...(corner === 'left' ? { left: view.left + CARD_GAP } : { right: CARD_GAP }),
  ...(corner === 'top' ? { top: view.top + CARD_GAP } : { bottom: view.foot + CARD_GAP }),
})

function Ring({ box }: { box: Box }) {
  const left = Math.max(EDGE, box.left - RING_GAP)
  const top = Math.max(EDGE, box.top - RING_GAP)
  const width = Math.min(document.documentElement.clientWidth - EDGE, box.left + box.width + RING_GAP) - left
  const height = Math.min(window.innerHeight - EDGE, box.top + box.height + RING_GAP) - top
  return width > 0 && height > 0 ? <div className={styles['ring']} data-tour-ring="" aria-hidden="true" style={{ left, top, width, height }} /> : null
}

interface TourCardProps {
  readonly ref?: Ref<HTMLElement>
  readonly steps: readonly TourStep[]
  readonly progress: TourProgress
  readonly look: Said | null
  /** The person has just done this step. */
  readonly ticked: boolean
  readonly style?: CSSProperties
  readonly onSkip: () => void
  readonly onLeave: () => void
  readonly onAgain: () => void
}

function endWords(steps: readonly TourStep[], progress: TourProgress): string {
  const done = steps.filter((step) => progress.passed[step.id] === 'done').length
  const counted = `${done} ${done === 1 ? 'step' : 'steps'}`
  return done === steps.length ? `You did all ${counted}.` : `You did ${counted} and skipped ${steps.length - done}.`
}

/** The small card. It draws any step of the table, and no button on it ever ticks one off. */
export function TourCard({ ref, steps, progress, look, ticked, style, onSkip, onLeave, onAgain }: TourCardProps) {
  const ids = useId()
  const step = stepNow(steps, progress)
  const markOf = (one: TourStep) => (one !== step ? progress.passed[one.id] : ticked ? 'done' : 'now')
  return (
    <section ref={ref} id={CARD_ID} className={styles['card']} style={style} tabIndex={-1} aria-labelledby={`${ids}-title`} aria-describedby={`${ids}-says`} data-tour-card="">
      <div className={styles['says']} aria-live="polite" aria-atomic="true">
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
              <p className={styles['why']}>To open it again, press your round initial, then Help and tour.</p>
            </>
          ) : ticked ? (
            <p className={styles['ticked']}>
              <IconCheck size={18} />
              Done
            </p>
          ) : (
            <>
              <p>{look?.say}</p>
              {look?.why ? <p className={styles['why']}>{look.why}</p> : null}
            </>
          )}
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
      </div>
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

interface Seen {
  readonly said: Said | null
  /** Where the ring goes, or null when there is nothing to point at. */
  readonly box: Box | null
  readonly corner: Corner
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

function bringIntoView(element: Element, view: View): void {
  const { top, bottom, height } = element.getBoundingClientRect()
  if (top >= view.top && bottom <= view.height - view.foot) return
  element.scrollIntoView({ block: height > view.height / 2 ? 'start' : 'center', behavior: motionAllowed() ? 'smooth' : 'auto' })
}

const START: Omit<Seen, 'said'> = { box: null, corner: 'right', view: { width: 0, height: 0, left: 0, top: 0, foot: 0 }, covered: false }

/** The step's own words, until the page has been looked at. */
const atFirst = (step: TourStep | null): Said | null => (step ? lookOf(step, (place) => place === step.looks[0].place, '') : null)

/** Follows what the step points at, frame by frame, because a page scrolls, loads and moves its parts without telling anyone. */
function useFollow(step: TourStep | null, pathname: string, card: RefObject<HTMLElement | null>): Seen {
  const [seen, setSeen] = useState<Seen & { readonly step: TourStep | null }>({ ...START, said: atFirst(step), step })
  useEffect(() => {
    let frame = 0
    let last = ''
    let brought: Element | null = null
    let corner: Corner = 'right'
    let said = atFirst(step)
    let missing: { readonly say: string; readonly since: number } | null = null

    function look(at: number) {
      const found = step ? lookOf(step, (place) => placeOnPage(place) !== null, pathname) : null
      if (found && found.say !== missing?.say) missing = { say: found.say, since: at }
      if (found === null || found.itself || (missing && at - missing.since >= MISSING_MS)) said = found
      const view = viewNow()
      const element = said?.place && said.place === found?.place ? placeOnPage(said.place) : null
      if (element && element !== brought) {
        brought = element
        bringIntoView(element, view)
      }
      const box = element ? boxOf(element) : null
      const focused = document.querySelector(':focus-visible')
      const others = [decisionOnPage(), focused && !card.current?.contains(focused) ? focused : null].filter((one) => one !== null).map(boxOf)
      if (card.current) corner = cornerFor(corner, boxOf(card.current), view, box, others)
      const next = { said, box, corner, view, covered: document.querySelector('dialog[open]') !== null }
      const key = JSON.stringify(next)
      if (key !== last) {
        last = key
        setSeen({ ...next, step })
      }
      frame = requestAnimationFrame(look)
    }
    frame = requestAnimationFrame(look)
    return () => cancelAnimationFrame(frame)
  }, [step, pathname, card])
  return seen.step === step ? seen : { ...seen, said: atFirst(step), box: null }
}
