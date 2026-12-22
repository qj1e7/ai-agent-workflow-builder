import { createContext, useContext } from 'react'

/**
 * The thread keeps every answer, but only the newest one has a main button. An older answer's buttons stay, quieter,
 * so the screen keeps one primary action.
 */
export const NewestAnswer = createContext(true)

export function useMainButton(): 'primary' | 'secondary' {
  return useContext(NewestAnswer) ? 'primary' : 'secondary'
}

/**
 * The latest reply, the current plan and its pending choices stay interactive through side questions.
 * After a correction the earlier card folds away and its old choices cannot change the next plan.
 */
export const CardLive = createContext(true)

/** A newer version of this tentative plan is already in the conversation. */
export const CardUpdated = createContext(false)

/** Sends words to the Planner as a new question. A cross's next step uses it, wherever the cross is drawn. Outside the thread there is none, so no such button is drawn. */
export const AskPlanner = createContext<((text: string) => void) | null>(null)
