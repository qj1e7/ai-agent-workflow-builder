import { ACT_AS_HEADER, ACT_AS_ENDED_WORDS, ACT_AS_WORDS, type ActAs } from './actAs'

export type SessionKind = 'dev' | 'oidc'

export type SessionStatus =
  | { readonly kind: 'signed-in' }
  | { readonly kind: 'signed-out' }
  | { readonly kind: 'expired' }
  | { readonly kind: 'failed'; readonly message: string }

export const SIGNED_IN: SessionStatus = { kind: 'signed-in' }
export const SIGNED_OUT: SessionStatus = { kind: 'signed-out' }
export const EXPIRED: SessionStatus = { kind: 'expired' }

export type Credentials = Readonly<Record<string, string>>

export class SignedOut extends Error {
  constructor() {
    super('Not signed in.')
    this.name = 'SignedOut'
  }
}

export class SessionChanged extends Error {
  constructor() {
    super('The account changed before the request could be sent.')
    this.name = 'SessionChanged'
  }
}

interface SessionBase {
  /** Present once Act as is laid over the session (withActAs). */
  readonly actAs?: ActAs
  cacheScope(this: void): string
  /** One stable object per state, so useSyncExternalStore compares by identity. */
  status(this: void): SessionStatus
  subscribe(this: void, listener: () => void): () => void
  credentials(this: void): Promise<Credentials>
  refusedByPlatform(this: void): void
}

export interface DevSession extends SessionBase {
  readonly kind: 'dev'
  choose(this: void, id: string): void
}

export interface OidcSession extends SessionBase {
  readonly kind: 'oidc'
  signIn(this: void, returnTo: string): Promise<void>
  signOut(this: void): Promise<void>
}

export type Session = DevSession | OidcSession

export type Boot<S extends Session = Session> =
  | { readonly kind: 'session'; readonly session: S }
  | { readonly kind: 'redirecting' }

export const DEFAULT_DEV_USER = 'alice'
const STORAGE_KEY = 'portal.dev-user'

export type DevUserStore = Pick<Storage, 'getItem' | 'setItem'>

function localStore(): DevUserStore | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

function storedDevUser(store: DevUserStore | null): string {
  try {
    return store?.getItem(STORAGE_KEY) || DEFAULT_DEV_USER
  } catch {
    return DEFAULT_DEV_USER
  }
}

export function createDevSession(store: DevUserStore | null = localStore()): DevSession {
  const listeners = new Set<() => void>()
  let current = storedDevUser(store)
  return {
    kind: 'dev',
    cacheScope: () => current,
    status: () => SIGNED_IN,
    subscribe: (listener) => {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    credentials: () => Promise.resolve({ 'X-Dev-User': current }),
    refusedByPlatform: () => undefined,
    choose: (id) => {
      if (id === current) return
      current = id
      try {
        store?.setItem(STORAGE_KEY, id)
      } catch {
        // The choice still holds for this tab when storage is blocked.
      }
      for (const listener of listeners) listener()
    },
  }
}

const API_PREFIX = '/api/'

function requestFor(input: RequestInfo | URL, init: RequestInit | undefined, origin: string): Request {
  // A relative path resolves against the Portal's origin, so Node and the browser build the same URL.
  return new Request(typeof input === 'string' ? new URL(input, origin) : input, init)
}

function notSignedIn(): Response {
  return new Response(JSON.stringify({ detail: 'Not signed in.' }), {
    status: 401,
    headers: { 'Content-Type': 'application/json' },
  })
}

declare const signed: unique symbol
/** The brand exists only in the type, and only authorizedFetch hands it out. */
export type SignedFetch = typeof fetch & { readonly [signed]: true }

async function detailOf(response: Response): Promise<string | null> {
  try {
    const body: unknown = await response.clone().json()
    const detail = (body as { detail?: unknown } | null)?.detail
    return typeof detail === 'string' && detail !== '' ? detail : null
  } catch {
    return null
  }
}

/**
 * A 403 on a request that sent X-Act-As may be the platform ending Act as (the person left the list, Act as was turned off, the
 * real person lost Admin) or an ordinary refusal of what the chosen person may do. Asking "who am I" with the same header tells
 * them apart, and a refusal there ends Act as with the platform's words. The chosen person is never kept after a refusal.
 */
async function endActAsIfRefused(actAs: ActAs, sent: string | null, response: Response, probe: () => Promise<Response>): Promise<void> {
  if (actAs.current() !== sent) return
  let words = await detailOf(response)
  if (words === null || !ACT_AS_WORDS.has(words)) {
    const check = await probe().catch(() => null)
    if (check?.status !== 403) return
    words = await detailOf(check)
  }
  if (actAs.current() === sent) actAs.refused(words ?? ACT_AS_ENDED_WORDS)
}

export function authorizedFetch(session: Session, fetchImpl: typeof fetch, origin: string): SignedFetch {
  const fetchSigned: typeof fetch = async (input, init) => {
    const request = requestFor(input, init, origin)
    const url = new URL(request.url)
    if (url.origin !== origin || !url.pathname.startsWith(API_PREFIX)) return fetchImpl(request)
    const owner = url.pathname === '/api/v1/planner/answer' || url.pathname === '/api/v1/planner/drafts' ? session.cacheScope() : null
    let credentials: Credentials
    try {
      credentials = await session.credentials()
    } catch (error) {
      if (error instanceof SignedOut) return notSignedIn()
      throw error
    }
    if (owner !== null && session.cacheScope() !== owner) throw new SessionChanged()
    for (const [name, value] of Object.entries(credentials)) request.headers.set(name, value)
    const probe = () => fetchImpl(new Request(new URL('/api/v1/me', origin), { headers: request.headers }))
    const response = await fetchImpl(request)
    if (response.status === 401) session.refusedByPlatform()
    else if (response.status === 403 && session.actAs && request.headers.has(ACT_AS_HEADER)) {
      await endActAsIfRefused(session.actAs, request.headers.get(ACT_AS_HEADER), response, probe)
    }
    return response
  }
  return fetchSigned as SignedFetch
}
