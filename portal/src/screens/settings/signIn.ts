import { waitForAnswer, type Answer } from '../../connect/signInReturn'
import type { FinishedOut, MoveOut, SignInAppOut } from '../../api/types'
import type { PendingTab } from '../../ui/newTab'

/** How long the platform keeps an attempt (ADR 0071, section 4). */
export const LASTS = 10 * 60 * 1000

export interface SignInCalls {
  readonly setApp: (clientId: string, clientSecret: string) => Promise<SignInAppOut>
  readonly start: (address: string) => Promise<string>
  readonly finish: (state: string, code: string) => Promise<FinishedOut>
  readonly move: (state: string) => Promise<FinishedOut>
  readonly cancel: (state: string) => Promise<void>
}

export type Ended = { readonly kind: 'finished'; readonly state: string; readonly found: FinishedOut } | { readonly kind: 'said no' | 'too late' | 'stopped' }

interface Waiting {
  readonly calls: SignInCalls
  readonly provider: string
  readonly address: string
  /** Opened in the press itself, or the browser blocks it. */
  readonly tab: PendingTab
  readonly stop: AbortSignal
  readonly onWaiting: (page: string) => void
  readonly onFinishing: () => void
  readonly wait?: (provider: string, state: string, signal: AbortSignal) => Promise<Answer | null>
  readonly lasts?: number
}

/** One sign-in, from the press to what the platform says. It listens before the tab leaves for the provider. */
export async function signIn({ calls, provider, address, tab, stop, onWaiting, onFinishing, wait = waitForAnswer, lasts = LASTS }: Waiting): Promise<Ended> {
  let page: string
  try {
    page = await calls.start(address)
  } catch (error) {
    tab.close()
    throw error
  }
  const state = new URL(page).searchParams.get('state') ?? ''
  const late = AbortSignal.timeout(lasts)
  const waiting = wait(provider, state, AbortSignal.any([stop, late]))
  if (stop.aborted) tab.close()
  else {
    tab.go(page)
    onWaiting(page)
  }
  const answer = await waiting
  if (answer?.code) {
    onFinishing()
    return { kind: 'finished', state, found: await calls.finish(state, answer.code) }
  }
  await calls.cancel(state).catch(() => undefined)
  return { kind: answer ? 'said no' : stop.aborted ? 'stopped' : 'too late' }
}

export const saidNoWords = (name: string): string => `You stopped the sign-in at ${name}. Nothing changed.`
export const TOO_LATE_WORDS = 'That sign-in ran out of time. Start again.'

export function movesWords({ account, address, was_account, was_address }: MoveOut): string {
  const now = `Use ${account} at ${address} instead of`
  if (was_address !== null && was_address !== address) return `${now} ${was_account ? `${was_account} at ` : ''}${was_address}?`
  return `${now} ${was_account && was_account !== account ? was_account : 'the sign-in it uses now'}?`
}

export function pausesWords(count: number): string {
  if (count === 0) return 'No live workflow pauses.'
  return count === 1 ? 'This pauses 1 live workflow until it is deployed again.' : `This pauses ${String(count)} live workflows until each is deployed again.`
}
