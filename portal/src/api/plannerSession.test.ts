import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { newIdempotencyKey } from './idempotency'
import { createOidcSession } from './oidc'
import { forgetPlan, planReference, rememberPlan, settlePlan } from './plannerSession'
import { SIGNED_IN } from './session'
import { fakeOidcClient } from './testing'

const chat = newIdempotencyKey()
const user = 'alice'
const acting = 'alice>bob'
const press = {
  key: newIdempotencyKey(), scope: acting,
  body: { chat, plan_id: newIdempotencyKey(), review_id: newIdempotencyKey(), revision: 4 },
}

describe('a Planner operation in this tab', () => {
  const data = new Map<string, string>()
  beforeEach(() => {
    data.clear()
    vi.stubGlobal('window', {
      sessionStorage: {
        get length() { return data.size },
        key: (index: number) => Array.from(data.keys())[index],
        getItem: (key: string) => data.get(key) ?? null,
        setItem: (key: string, value: string) => data.set(key, value),
        removeItem: (key: string) => data.delete(key),
      },
    })
  })
  afterEach(() => { vi.unstubAllGlobals() })

  it('retains only a chat reference while planning and only opaque keys after a press', () => {
    rememberPlan(user, chat)
    expect(Array.from(data.values()).map(value => JSON.parse(value) as unknown)).toEqual([{ chat }])
    expect(planReference(user)).toEqual({ chat, press: null })
    expect(planReference(acting)).toBeNull()
    const withExtra = { ...press, body: { ...press.body, request: 'Private note' } }
    rememberPlan(acting, chat, withExtra)
    expect(planReference(acting)).toEqual({ chat, press })
    expect(planReference('bob')).toBeNull()
    expect(planReference('carol>bob')).toBeNull()
    expect(Array.from(data.values()).join('')).not.toContain('Private note')
    forgetPlan(acting)
    expect(planReference(acting)).toBeNull()
    expect(planReference(user)).toEqual({ chat, press: null })
  })

  it('settles only the matching request when a receipt arrives after an identity change', () => {
    rememberPlan(user, chat)
    rememberPlan(acting, chat, press)
    settlePlan(acting, chat, 'finished', newIdempotencyKey())
    expect(planReference(acting)?.press).toEqual(press)
    settlePlan(acting, chat, 'active', press.key)
    expect(planReference(acting)).toEqual({ chat, press: null })
    const later = { ...press, key: newIdempotencyKey() }
    rememberPlan(acting, chat, later)
    settlePlan(acting, chat, 'finished')
    expect(planReference(acting)?.press).toEqual(later)
    settlePlan(acting, chat, 'finished', later.key)
    expect(planReference(acting)).toBeNull()
    expect(planReference(user)).toEqual({ chat, press: null })
  })

  it('leaves other storage alone on sign-out and forgets every effective identity', async () => {
    data.set('unrelated', 'present')
    rememberPlan(acting, chat, press)
    rememberPlan(user, chat)
    await createOidcSession(fakeOidcClient(), null, SIGNED_IN).signOut()
    expect(Array.from(data)).toEqual([['unrelated', 'present']])
  })

  it('ignores broken and mismatched references and works when the browser blocks storage', () => {
    rememberPlan(user, chat, press)
    expect(planReference(user)).toBeNull()
    rememberPlan(acting, chat, press)
    for (const key of data.keys()) {
      data.set(key, JSON.stringify({ ...press.body, key: press.key, revision: 0 }))
      expect(planReference(acting)).toBeNull()
      data.set(key, 'not JSON')
      expect(planReference(acting)).toBeNull()
    }
    vi.stubGlobal('window', { get sessionStorage() { throw new Error('blocked') } })
    rememberPlan(user, chat)
    expect(planReference(user)).toBeNull()
    forgetPlan()
  })
})
