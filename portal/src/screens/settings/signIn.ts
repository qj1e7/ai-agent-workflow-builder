import { waitForAnswer, type Answer } from '../../connect/signInReturn'
import type { FinishedOut, MoveOut, SignInAppOut, StartIn } from '../../api/types'
import type { PendingTab } from '../../ui/newTab'

/** How long the platform keeps an attempt (ADR 0071, section 4). */
export const LASTS = 10 * 60 * 1000

/** What the Admin lets workflows do with a person's sign-in (ADR 0071, section 6). */
export type Access = StartIn['access']

export interface SignInCalls {
  readonly setApp: (clientId: string, clientSecret: string) => Promise<SignInAppOut>
  readonly start: (address: string, access: Access) => Promise<string>
  readonly finish: (state: string, code: string) => Promise<FinishedOut>
  readonly move: (state: string) => Promise<FinishedOut>
  readonly cancel: (state: string) => Promise<void>
}

export type Ended = { readonly kind: 'finished'; readonly state: string; readonly found: FinishedOut } | { readonly kind: 'said no' | 'too late' | 'stopped' }

interface Waiting {
  readonly calls: SignInCalls
  readonly provider: string
  readonly address: string
  readonly access: Access
  /** Opened in the press itself, or the browser blocks it. */
  readonly tab: PendingTab
  readonly stop: AbortSignal
  readonly onWaiting: (page: string) => void
  readonly onFinishing: () => void
  readonly wait?: (provider: string, state: string, signal: AbortSignal) => Promise<Answer | null>
  readonly lasts?: number
}

/** One sign-in, from the press to what the platform says. It listens before the tab leaves for the provider. */
export async function signIn({ calls, provider, address, access, tab, stop, onWaiting, onFinishing, wait = waitForAnswer, lasts = LASTS }: Waiting): Promise<Ended> {
  let page: string
  try {
    page = await calls.start(address, access)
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

const placed = (account: string | null, address: string | null): string => [account, address].filter((part) => part !== null).join(' at ')

export function movesWords({ account, address, was_account, was_address, less }: MoveOut): string {
  const can = less === null ? '' : ` It can only ${less}.`
  const moved = was_address !== address || was_account !== account
  if (less !== null && !moved) return `Use a sign-in that can do less?${can}`
  const now = `Use ${placed(account, address)}`
  if (was_address === null && was_account === null) return `${now}?${can}`
  if (was_address !== address) return `${now} instead of ${placed(was_account, was_address)}?${can}`
  return `${now} instead of ${was_account !== null && was_account !== account ? was_account : 'the one it uses now'}?${can}`
}

export function pausesWords(count: number): string {
  if (count === 0) return 'No live workflow pauses.'
  return count === 1 ? 'This pauses a live workflow until it is deployed again:' : 'This pauses these live workflows until each is deployed again:'
}

export const usedWords = (name: string, count: number): { readonly heading: string; readonly then: string } =>
  count === 1
    ? { heading: `A live workflow uses ${name}`, then: 'With the same address and account, it uses the new key. With another, it pauses until it is deployed again.' }
    : { heading: `Live workflows that use ${name}`, then: 'With the same address and account, they use the new key. With another, they pause until each is deployed again.' }
