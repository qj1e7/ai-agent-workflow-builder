import { createContext, useContext, useMemo, useSyncExternalStore, type ReactNode } from 'react'
import { createApiClient, type ApiClient } from './client'
import { wallClock, type RunClock } from './clock'
import type { ActAs, ActAsRefusal } from './actAs'
import { errorWords } from './errors'
import { authorizedFetch, type Session, type SessionStatus, type SignedFetch } from './session'

export interface ApiEnvironment {
  readonly session: Session
  readonly fetch: SignedFetch
  readonly client: ApiClient
  readonly clock: RunClock
}

const ApiContext = createContext<ApiEnvironment | null>(null)

interface ApiProviderProps {
  session: Session
  platformFetch: typeof fetch
  clock?: RunClock
  baseUrl?: string
  origin?: string
  children: ReactNode
}

export function ApiProvider({
  session,
  platformFetch,
  clock = wallClock,
  baseUrl = '',
  origin = window.location.origin,
  children,
}: ApiProviderProps) {
  const value = useMemo<ApiEnvironment>(() => {
    const fetchImpl = authorizedFetch(session, platformFetch, origin)
    return { session, fetch: fetchImpl, clock, client: createApiClient(fetchImpl, baseUrl) }
  }, [session, platformFetch, clock, baseUrl, origin])
  return <ApiContext.Provider value={value}>{children}</ApiContext.Provider>
}

function useEnvironment(): ApiEnvironment {
  const value = useContext(ApiContext)
  if (!value) throw new Error('ApiProvider is missing above this component.')
  return value
}

export function useApiClient(): ApiClient {
  return useEnvironment().client
}

export function useApiFetch(): SignedFetch {
  return useEnvironment().fetch
}

export function useRunClock(): RunClock {
  return useEnvironment().clock
}

export function useSession(): Session {
  return useEnvironment().session
}

export function useCacheScope(): string {
  const session = useSession()
  return useSyncExternalStore(session.subscribe, session.cacheScope, session.cacheScope)
}

/**
 * The cache scope a press was made under, for a mutation's options. `onMutate` takes it at the press, and the mutation hands it to
 * `onSuccess`, `onError` and `onSettled`, so an answer or a refusal that lands after the person switched account or Act as is kept
 * or read again for whoever pressed, never in the cache the new identity reads (C15). React passes a waiting mutation the newest
 * render's options, so a scope those callbacks read for themselves would be the new identity's.
 */
export const pressedAs = (scope: string) => ({ onMutate: (): string => scope })

export function useSessionStatus(): SessionStatus {
  const session = useSession()
  return useSyncExternalStore(session.subscribe, session.status, session.status)
}

export function useErrorWords(): (error: unknown) => string {
  const { kind } = useSession()
  return (error) => errorWords(error, kind)
}

const NOBODY = () => null
const NEVER = () => () => undefined

/** Who this tab acts as (the id, or null), and what ends or starts it. Without Act as laid over the session it is always null. */
export function useActAs(): { readonly id: string | null; readonly choose: (id: string | null) => void; readonly refusal: ActAsRefusal | null; readonly clearRefusal: () => void } {
  const actAs: ActAs | undefined = useSession().actAs
  const id = useSyncExternalStore(actAs?.subscribe ?? NEVER, actAs?.current ?? NOBODY, actAs?.current ?? NOBODY)
  const refusal = useSyncExternalStore(actAs?.subscribe ?? NEVER, actAs?.refusal ?? NOBODY, actAs?.refusal ?? NOBODY)
  return { id, choose: actAs?.choose ?? (() => undefined), refusal, clearRefusal: actAs?.clearRefusal ?? (() => undefined) }
}
