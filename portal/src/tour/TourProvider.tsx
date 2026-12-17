import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'
import { notOnTheList } from '../api/me'
import type { Me } from '../api/types'
import { Toast, type ToastMessage } from '../ui/Toast'
import { useKeptTour } from './kept'

/** The card, its steps and where they point. Nobody loads it before they start the tour. */
type TourCode = typeof import('./Tour')

/** After a new version of the app goes out, the old page asks for code that is gone, and only a reload finds the new one. */
export const TOUR_NOT_LOADED = 'Help and tour didn’t load. Reload the page, then try again.'

/** Every role has steps of its own, so this answers without loading them. */
export const hasTour = (person: Me): boolean => !notOnTheList(person) && person.roles.length > 0

const StartTour = createContext<(() => void) | null>(null)

/** Opens the person's tour where they left it and moves focus to its card, or null when there is no tour for them. */
export const useStartTour = (): (() => void) | null => useContext(StartTour)

export function TourProvider({ person, children }: { person: Me | null; children: ReactNode }) {
  const going = useKeptTour(person?.id ?? null).open && person !== null && hasTour(person)
  const [code, setCode] = useState<TourCode | null>(null)
  const [problem, setProblem] = useState<ToastMessage | null>(null)
  const load = useCallback((then: (loaded: TourCode) => void) => {
    import('./Tour').then(then, () => setProblem((last) => ({ id: (last?.id ?? 0) + 1, text: TOUR_NOT_LOADED })))
  }, [])

  useEffect(() => {
    if (going && code === null) load(setCode)
  }, [going, code, load])

  const start = useCallback(() => {
    if (person === null) return
    const pressed = document.activeElement
    load((loaded) => {
      flushSync(() => {
        setCode(loaded)
        loaded.openTour(person)
      })
      // On a slow line the person may have gone on to something else by now, and focus stays there.
      if (document.activeElement === pressed) document.getElementById(loaded.CARD_ID)?.focus()
    })
  }, [person, load])

  return (
    <StartTour.Provider value={person !== null && hasTour(person) ? start : null}>
      {children}
      {going && code ? <code.Tour key={person.id} person={person} /> : null}
      <Toast message={problem} onDismiss={() => setProblem(null)} />
    </StartTour.Provider>
  )
}
