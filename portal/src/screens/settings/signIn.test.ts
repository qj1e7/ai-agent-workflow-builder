import { describe, expect, it } from 'vitest'
import type { Answer } from '../../connect/signInReturn'
import type { FinishedOut } from '../../api/types'
import { movesWords, pausesWords, signIn, type SignInCalls } from './signIn'

const PAGE = 'https://auth.atlassian.com/authorize?client_id=x&state=its-own-state'
const FOUND: FinishedOut = { system: null, moves: null }

function play({ answer, lasts }: { answer: Answer | null | 'never'; lasts?: number }) {
  const did: string[] = []
  const stop = new AbortController()
  const calls: SignInCalls = {
    setApp: () => Promise.reject(new Error('not asked')),
    start: (address) => Promise.resolve((did.push(`start ${address}`), PAGE)),
    finish: (state, code) => Promise.resolve((did.push(`finish ${state} ${code}`), FOUND)),
    move: () => Promise.resolve(FOUND),
    cancel: (state) => Promise.resolve(void did.push(`cancel ${state}`)),
  }
  const ended = signIn({
    calls,
    provider: 'atlassian',
    address: 'https://codesparks.atlassian.net',
    tab: { go: (url) => did.push(`tab ${url}`), close: () => did.push('tab closed') },
    stop: stop.signal,
    onWaiting: () => did.push('waiting'),
    onFinishing: () => did.push('finishing'),
    ...(lasts === undefined ? {} : { lasts }),
    wait: (provider, state, signal) => {
      did.push(`listen ${provider} ${state}`)
      if (answer !== 'never') return Promise.resolve(answer)
      return new Promise((resolve) => signal.addEventListener('abort', () => resolve(null)))
    },
  })
  return { did, stop, ended }
}

describe('one sign-in', () => {
  it('listens before the tab leaves, then finishes with its own state', async () => {
    const { did, ended } = play({ answer: { provider: 'atlassian', state: 'its-own-state', code: 'c' } })
    expect(await ended).toEqual({ kind: 'finished', state: 'its-own-state', found: FOUND })
    expect(did).toEqual(['start https://codesparks.atlassian.net', 'listen atlassian its-own-state', `tab ${PAGE}`, 'waiting', 'finishing', 'finish its-own-state c'])
  })

  it('ends the attempt when the person says no, stops waiting or takes too long', async () => {
    const saidNo = play({ answer: { provider: 'atlassian', state: 'its-own-state', code: null } })
    expect(await saidNo.ended).toEqual({ kind: 'said no' })
    const late = play({ answer: 'never', lasts: 5 })
    expect(await late.ended).toEqual({ kind: 'too late' })
    const stopped = play({ answer: 'never' })
    setTimeout(() => stopped.stop.abort(), 5)
    expect(await stopped.ended).toEqual({ kind: 'stopped' })
    for (const { did } of [saidNo, late, stopped]) {
      expect(did.at(-1)).toBe('cancel its-own-state')
      expect(did).not.toContain('finishing')
    }
  })
})

describe('the question before another account is used', () => {
  const MOVES = { address: 'https://a.atlassian.net', account: 'Support bot', was_address: 'https://a.atlassian.net', was_account: 'Workflow builder', pauses: 2 }

  it('names both, and the site too when that changes', () => {
    expect(movesWords(MOVES)).toBe('Use Support bot at https://a.atlassian.net instead of Workflow builder?')
    expect(movesWords({ ...MOVES, was_address: 'https://b.atlassian.net' })).toBe('Use Support bot at https://a.atlassian.net instead of Workflow builder at https://b.atlassian.net?')
    expect(movesWords({ ...MOVES, was_account: 'Support bot' })).toBe('Use Support bot at https://a.atlassian.net instead of the sign-in it uses now?')
  })

  it('counts what pauses', () => {
    expect([0, 1, 2].map(pausesWords)).toEqual(['No live workflow pauses.', 'This pauses 1 live workflow until it is deployed again.', 'This pauses 2 live workflows until each is deployed again.'])
  })
})
