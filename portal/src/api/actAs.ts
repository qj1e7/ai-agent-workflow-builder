import type { Session } from './session'

/** The platform's own words for an Act as it ends (platform-api auth.py). Any other 403 is checked with a second request. */
export const ACT_AS_WORDS: ReadonlySet<string> = new Set(['Act as is off here.', 'Only an Admin can act as someone.', 'That person isn’t on the People list.', 'Send one X-Act-As header, with a person’s id.'])
export const ACT_AS_ENDED_WORDS = 'Act as ended. You are back as yourself.'

/** The header an Admin sends to use the app as someone else (ADR 0069, section 5). */
export const ACT_AS_HEADER = 'X-Act-As'

const STORAGE_KEY = 'portal.act-as'

/** Why the platform stopped an Act as, shown once. A new id shows it afresh. */
export interface ActAsRefusal {
  readonly id: number
  readonly words: string
}

export interface ActAs {
  /** The id of the person being acted as, or null. */
  current(this: void): string | null
  /** null goes back to the real person. */
  choose(this: void, id: string | null): void
  refusal(this: void): ActAsRefusal | null
  /** The platform refused: back to the real person, with its words. */
  refused(this: void, words: string): void
  clearRefusal(this: void): void
  subscribe(this: void, listener: () => void): () => void
}

/** sessionStorage, so closing the tab ends Act as. */
export type ActAsStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

function tabStore(): ActAsStorage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function createActAs(store: ActAsStorage | null = tabStore()): ActAs {
  const listeners = new Set<() => void>()
  let current: string | null = null
  try {
    current = store?.getItem(STORAGE_KEY) || null
  } catch {
    current = null
  }
  let refusal: ActAsRefusal | null = null
  let counter = 0
  const tell = () => {
    for (const listener of listeners) listener()
  }
  function set(id: string | null): void {
    current = id
    try {
      if (id === null) store?.removeItem(STORAGE_KEY)
      else store?.setItem(STORAGE_KEY, id)
    } catch {
      // The choice still holds for this tab when storage is blocked.
    }
  }
  return {
    current: () => current,
    choose: (id) => {
      if (id === current) return
      refusal = null
      set(id)
      tell()
    },
    refusal: () => refusal,
    refused: (words) => {
      if (current === null) return
      set(null)
      counter += 1
      refusal = { id: counter, words }
      tell()
    },
    clearRefusal: () => {
      if (refusal === null) return
      refusal = null
      tell()
    },
    subscribe: (listener) => {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
  }
}

/**
 * The session with Act as laid over it, in one place: every request adds X-Act-As beside the real credentials, and the cache
 * scope names the person acted as, so the two people's data never share a cache entry.
 */
export function withActAs<S extends Session>(session: S, actAs: ActAs): S {
  return {
    ...session,
    actAs,
    cacheScope: () => {
      const as = actAs.current()
      return as === null ? session.cacheScope() : `${session.cacheScope()}>${as}`
    },
    subscribe: (listener) => {
      const stopSession = session.subscribe(listener)
      const stopActAs = actAs.subscribe(listener)
      return () => {
        stopSession()
        stopActAs()
      }
    },
    credentials: async () => {
      const credentials = await session.credentials()
      const as = actAs.current()
      return as === null ? credentials : { ...credentials, [ACT_AS_HEADER]: as }
    },
  }
}
