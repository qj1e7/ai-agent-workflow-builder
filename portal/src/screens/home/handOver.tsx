import { createContext, useContext, useState, type ReactNode } from 'react'

/**
 * One Planner answer's request, which Build it with any n8n block hands to the drafter. Each set-up card the answer draws joins, and
 * gives way once the request is handed over, so the request leaves one draft: the drafted workflow.
 */
export interface HandOver {
  /** Joins with what the card does once handed over. Answers the leave. */
  readonly join: (giveWay: () => void) => () => void
  readonly handOver: () => void
}

export function handOverScope(): HandOver {
  const cards = new Set<() => void>()
  return {
    join: (giveWay) => {
      cards.add(giveWay)
      return () => {
        cards.delete(giveWay)
      }
    },
    handOver: () => {
      for (const giveWay of [...cards]) giveWay()
    },
  }
}

const HandOverContext = createContext<HandOver | null>(null)

/** The answer's hand-over, or null outside an answer that can hand its request over. */
export function useHandOver(): HandOver | null {
  return useContext(HandOverContext)
}

/** The scope of one answer, around its cards and its Build it with any n8n block. */
export function HandsOver({ children }: { children: ReactNode }) {
  const [scope] = useState(handOverScope)
  return <HandOverContext.Provider value={scope}>{children}</HandOverContext.Provider>
}
