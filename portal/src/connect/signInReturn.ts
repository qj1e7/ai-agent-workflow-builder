/**
 * Two tabs of ours in one sign-in (ADR 0071, section 4). The tab the provider sends back takes the code out of its address bar and
 * hands it to the tab that waits, over a channel the browser gives only to pages of our own origin. It calls nothing itself.
 */
export const CONNECT_PATH = '/connect/'
const CHANNEL = 'sign-in'
/** How long the returning tab waits for a tab of ours to take its answer. */
export const TAKEN_WITHIN = 2000

export interface Answer {
  readonly provider: string
  readonly state: string
  /** Null when the person said no at the provider. */
  readonly code: string | null
}

type Message = ({ readonly kind: 'answer' } & Answer) | { readonly kind: 'taken'; readonly state: string }

function readMessage(data: unknown): Message | null {
  if (typeof data !== 'object' || data === null) return null
  const { kind, provider, state, code } = data as Record<string, unknown>
  if (typeof state !== 'string') return null
  if (kind === 'taken') return { kind, state }
  if (kind !== 'answer' || typeof provider !== 'string' || (code !== null && typeof code !== 'string')) return null
  return { kind, provider, state, code }
}

/** What the provider sent back, taken out of the address bar and the tab's history before anything else runs. */
export function takeAnswer(location: Pick<Location, 'pathname' | 'search'>, replacePath: (path: string) => void): Answer | null {
  const asked = new URLSearchParams(location.search)
  replacePath(location.pathname)
  const provider = location.pathname.slice(CONNECT_PATH.length)
  const state = asked.get('state')
  const code = asked.get('code')
  if (!/^[a-z]+$/.test(provider) || !state || (!code && !asked.has('error'))) return null
  return { provider, state, code: asked.has('error') ? null : code }
}

/** Hands the answer on. False when no tab of ours was waiting for it. */
export function passOn(answer: Answer, within = TAKEN_WITHIN): Promise<boolean> {
  return new Promise((resolve) => {
    const channel = new BroadcastChannel(CHANNEL)
    const done = (taken: boolean) => {
      clearTimeout(timer)
      channel.close()
      resolve(taken)
    }
    const timer = setTimeout(() => done(false), within)
    channel.onmessage = (event: MessageEvent<unknown>) => {
      const message = readMessage(event.data)
      if (message?.kind === 'taken' && message.state === answer.state) done(true)
    }
    channel.postMessage({ kind: 'answer', ...answer } satisfies Message)
  })
}

/** Waits for the one answer to this attempt, and takes no other message. Null once `signal` ends the wait. */
export function waitForAnswer(provider: string, state: string, signal: AbortSignal): Promise<Answer | null> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve(null)
      return
    }
    const channel = new BroadcastChannel(CHANNEL)
    const stop = () => {
      channel.close()
      resolve(null)
    }
    signal.addEventListener('abort', stop, { once: true })
    channel.onmessage = (event: MessageEvent<unknown>) => {
      const message = readMessage(event.data)
      if (message?.kind !== 'answer' || message.state !== state || message.provider !== provider) return
      signal.removeEventListener('abort', stop)
      channel.postMessage({ kind: 'taken', state } satisfies Message)
      channel.close()
      resolve({ provider, state, code: message.code })
    }
  })
}
