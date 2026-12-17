import { afterEach, describe, expect, it } from 'vitest'
import { passOn, takeAnswer, waitForAnswer } from './signInReturn'

const stops: AbortController[] = []
function waiting(provider: string, state: string) {
  const stop = new AbortController()
  stops.push(stop)
  return { answer: waitForAnswer(provider, state, stop.signal), stop }
}
afterEach(() => stops.splice(0).forEach((stop) => stop.abort()))

const ANSWER = { provider: 'atlassian', state: 'its-own-state', code: 'a-made-up-code' }

describe('the page a provider sends people back to', () => {
  const take = (pathname: string, search: string) => {
    const paths: string[] = []
    return { answer: takeAnswer({ pathname, search }, (path) => paths.push(path)), paths }
  }

  it('takes the code out of the address bar, whatever else came with it', () => {
    expect(take('/connect/atlassian', '?code=c&state=s')).toEqual({ answer: { provider: 'atlassian', state: 's', code: 'c' }, paths: ['/connect/atlassian'] })
    expect(take('/connect/atlassian', '?code=c').paths).toEqual(['/connect/atlassian'])
  })

  it('keeps no word of a refusal, and no code beside one', () => {
    expect(take('/connect/atlassian', '?error=access_denied&error_description=Call+this+number&state=s&code=c').answer).toEqual({ provider: 'atlassian', state: 's', code: null })
  })

  it('takes nothing from an address that is not whole', () => {
    for (const [path, search] of [['/connect/atlassian', ''], ['/connect/atlassian', '?code=c'], ['/connect/atlassian', '?state=s'], ['/connect/', '?code=c&state=s'], ['/connect/https://x.example', '?code=c&state=s']] as const) expect(take(path, search).answer).toBeNull()
  })
})

describe('handing the answer on', () => {
  it('reaches the tab that waits for it, and says so', async () => {
    const { answer } = waiting('atlassian', 'its-own-state')
    expect(await passOn(ANSWER)).toBe(true)
    expect(await answer).toEqual(ANSWER)
  })

  it('is not taken by a tab that waits for another state or another provider', async () => {
    const otherState = waiting('atlassian', 'another-state')
    const otherProvider = waiting('another', 'its-own-state')
    expect(await passOn(ANSWER, 50)).toBe(false)
    for (const one of [otherState, otherProvider]) {
      one.stop.abort()
      expect(await one.answer).toBeNull()
    }
  })

  it('is not taken once the wait is over', async () => {
    const { answer, stop } = waiting('atlassian', 'its-own-state')
    stop.abort()
    expect(await answer).toBeNull()
    expect(await passOn(ANSWER, 50)).toBe(false)
  })

  it('is taken once', async () => {
    const { answer } = waiting('atlassian', 'its-own-state')
    await passOn(ANSWER)
    await answer
    expect(await passOn(ANSWER, 50)).toBe(false)
  })

  it('reads no other message', async () => {
    const { answer, stop } = waiting('atlassian', 'its-own-state')
    const channel = new BroadcastChannel('sign-in')
    for (const other of ['its-own-state', null, { state: 'its-own-state', code: 'x', provider: 'atlassian' }, { kind: 'answer', state: 'its-own-state', provider: 'atlassian', code: 7 }]) channel.postMessage(other)
    await new Promise((resolve) => setTimeout(resolve, 30))
    channel.close()
    stop.abort()
    expect(await answer).toBeNull()
  })
})
