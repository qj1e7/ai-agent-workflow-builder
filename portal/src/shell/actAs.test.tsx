import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import capabilities from '../../../contracts/fixtures/planner/capabilities.json'
import meActing from '../../../contracts/fixtures/settings/me.acting.json'
import meApprovalOff from '../../../contracts/fixtures/settings/me.approval_off.json'
import { createActAs, withActAs, type ActAsStorage } from '../api/actAs'
import { ApiProvider } from '../api/context'
import { authorizedFetch, createDevSession } from '../api/session'
import type { DevUser, Me } from '../api/types'
import { setTeamZone } from '../screens/workflows/times'
import { ApprovalColumn } from './ApprovalBanner'
import { chipLines, chipName, listedRoles, PersonMenu } from './PersonChip'

const ORIGIN = 'http://portal.test'
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').replace(/ ([,.])/g, '$1').trim()

function memoryStorage(initial: Record<string, string> = {}): ActAsStorage & { readonly data: Record<string, string> } {
  const data = { ...initial }
  return {
    data,
    getItem: (key) => data[key] ?? null,
    setItem: (key, value) => {
      data[key] = value
    },
    removeItem: (key) => {
      delete data[key]
    },
  }
}

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'admin'], on_list: true, can_act_as: true }
const CAROL_ME: Me = { id: 'carol', display: 'Carol', roles: ['operator'], on_list: true }
const ACTING: Me = meActing as Me
const BOB = { id: 'bob', display: 'Bob', operator: false, approver: true, admin: false }
const CAROL = { id: 'carol', display: 'Carol', operator: true, approver: false, admin: false }
const ALICE_ROW = { id: 'alice', display: 'Alice', operator: true, approver: false, admin: true }

const menu = (person: Me, people: readonly (typeof BOB)[] | null = [ALICE_ROW, BOB, CAROL], onSignOut: (() => void) | null = () => undefined, onWhatItCanDo: (() => void) | null = null) =>
  renderToStaticMarkup(<PersonMenu id="m" person={person} people={people} failed={false} onActAs={() => undefined} onWhatItCanDo={onWhatItCanDo} onSignOut={onSignOut} />)

describe('Act as in the tab', () => {
  it('keeps the chosen person in the tab’s storage and drops it on Back to me', () => {
    const storage = memoryStorage()
    const actAs = createActAs(storage)
    actAs.choose('bob')
    expect(actAs.current()).toBe('bob')
    expect(storage.data['portal.act-as']).toBe('bob')
    expect(createActAs(storage).current()).toBe('bob')
    actAs.choose(null)
    expect(actAs.current()).toBeNull()
    expect(storage.data['portal.act-as']).toBeUndefined()
  })

  it('works with storage blocked, for this tab only', () => {
    const blocked: ActAsStorage = {
      getItem: () => {
        throw new Error('blocked')
      },
      setItem: () => {
        throw new Error('blocked')
      },
      removeItem: () => {
        throw new Error('blocked')
      },
    }
    const actAs = createActAs(blocked)
    actAs.choose('bob')
    expect(actAs.current()).toBe('bob')
  })

  it('adds X-Act-As beside the real credentials, and keys the caches on the person acted as', async () => {
    const actAs = createActAs(memoryStorage())
    const session = withActAs(createDevSession({ getItem: () => 'alice', setItem: () => undefined }), actAs)
    expect(await session.credentials()).toEqual({ 'X-Dev-User': 'alice' })
    const mine = session.cacheScope()
    actAs.choose('bob')
    expect(await session.credentials()).toEqual({ 'X-Dev-User': 'alice', 'X-Act-As': 'bob' })
    expect(session.cacheScope()).not.toBe(mine)
    actAs.choose(null)
    expect(await session.credentials()).toEqual({ 'X-Dev-User': 'alice' })
    expect(session.cacheScope()).toBe(mine)
  })

  it('tells a listener when Act as starts or ends', () => {
    const actAs = createActAs(memoryStorage())
    const session = withActAs(createDevSession(null), actAs)
    const listener = vi.fn()
    session.subscribe(listener)
    actAs.choose('bob')
    actAs.choose(null)
    expect(listener).toHaveBeenCalledTimes(2)
  })
})

describe('a refused Act as', () => {
  function setup(answers: (request: Request) => Response) {
    const actAs = createActAs(memoryStorage())
    const session = withActAs(createDevSession(null), actAs)
    const seen: Request[] = []
    const platform = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const request = new Request(input, init)
      seen.push(request)
      return Promise.resolve(answers(request))
    })
    return { actAs, seen, send: authorizedFetch(session, platform, ORIGIN) }
  }
  const refusal = (detail: string) => new Response(JSON.stringify({ detail }), { status: 403, headers: { 'Content-Type': 'application/json' } })

  it('sends X-Act-As on the next request, and stops sending it after Back to me', async () => {
    const { actAs, seen, send } = setup(() => new Response('{}'))
    actAs.choose('bob')
    await send('/api/v1/me')
    actAs.choose(null)
    await send('/api/v1/me')
    expect(seen[0]?.headers.get('X-Act-As')).toBe('bob')
    expect(seen[1]?.headers.has('X-Act-As')).toBe(false)
  })

  it('clears Act as on the platform’s own refusal and keeps its words', async () => {
    const { actAs, send } = setup(() => refusal('That person isn’t on the People list.'))
    actAs.choose('bob')
    await send('/api/v1/runs')
    expect(actAs.current()).toBeNull()
    expect(actAs.refusal()?.words).toBe('That person isn’t on the People list.')
  })

  it('clears Act as on any other 403 that “who am I” also refuses, with that answer’s words', async () => {
    const { actAs, send } = setup((request) => (new URL(request.url).pathname === '/api/v1/me' ? refusal('Only an Admin can act as someone.') : refusal('Operators only.')))
    actAs.choose('bob')
    await send('/api/v1/runs')
    expect(actAs.current()).toBeNull()
    expect(actAs.refusal()?.words).toBe('Only an Admin can act as someone.')
  })

  it('keeps Act as when the 403 is only what the chosen person may not do', async () => {
    const { actAs, send } = setup((request) => (new URL(request.url).pathname === '/api/v1/me' ? new Response('{}') : refusal('Operators only.')))
    actAs.choose('bob')
    await send('/api/v1/runs')
    expect(actAs.current()).toBe('bob')
    expect(actAs.refusal()).toBeNull()
  })

  it('does nothing about a 403 while nobody is acted as', async () => {
    const { actAs, send } = setup(() => refusal('Act as is off here.'))
    await send('/api/v1/runs')
    expect(actAs.refusal()).toBeNull()
  })
})

describe('the person menu', () => {
  it('is named for who is acting', () => {
    expect(chipName(ALICE)).toBe('Alice, Operator and Admin')
    expect(chipName(ACTING)).toBe('Alice, acting as Carol, Operator')
  })

  it('shows the person’s name over their roles, or over who they act as, as Direction B draws it', () => {
    expect(chipLines(ALICE)).toEqual(['Alice', 'Operator and Admin'])
    expect(chipLines(ACTING)).toEqual(['Alice', 'acting as Carol, Operator'])
  })

  it('says roles in words, as the People list has them', () => {
    expect(listedRoles(ALICE_ROW)).toBe('Operator and Admin')
    expect(listedRoles(BOB)).toBe('Approver')
    expect(listedRoles({ operator: true, approver: true, admin: true })).toBe('Operator, Approver and Admin')
  })

  it('heads with the initial, name and roles, and Sign out comes last', () => {
    const html = menu(ALICE)
    expect(html).toContain('role="menu"')
    expect(text(html)).toMatch(/^A Alice Operator and Admin Act as/)
    expect(text(html)).toMatch(/Sign out$/)
  })

  it('lists the others under Act as, with their roles, and not the person themself', () => {
    const html = menu(ALICE)
    expect(text(html)).toContain('Act as Bob, Approver Carol, Operator Sign out')
    expect(html).not.toMatch(/role="menuitem"[^>]*>\s*<span[^>]*>Alice/)
    expect(html.match(/role="menuitem"/g)).toHaveLength(3)
  })

  it('names each person to a screen reader as it reads on screen, with no space before the comma (walk Z1, polish 15)', () => {
    const names = [...menu(ALICE).matchAll(/role="menuitem"[^>]*aria-label="([^"]*)"/g)].map((m) => m[1])
    expect(names).toEqual(['Bob, Approver', 'Carol, Operator'])
  })

  it('has no Act as group when the platform does not offer it', () => {
    const html = menu({ ...ALICE, can_act_as: false })
    expect(html).not.toContain('Act as')
    expect(menu({ id: 'bob', display: 'Bob', roles: ['approver'] })).not.toContain('Act as')
  })

  it('while acting, says who and offers only Back to me', () => {
    const html = menu(ACTING)
    expect(text(html)).toContain('Carol Operator Alice, acting as Carol')
    expect(text(html)).toContain('Act as Back to me')
    expect(html).not.toContain('Bob')
    expect(html.match(/role="menuitem"/g)).toHaveLength(2)
  })

  it('on a local sign-in, ends with Switch to: every other demo user with their roles, and not the person themself', () => {
    const users: DevUser[] = [
      { id: 'alice', display: 'Alice', roles: ['operator', 'admin'] },
      { id: 'bob', display: 'Bob', roles: ['approver', 'admin'] },
      { id: 'carol', display: 'Carol', roles: ['operator'] },
    ]
    const html = renderToStaticMarkup(<PersonMenu id="m" person={ALICE} people={[ALICE_ROW, BOB, CAROL]} failed={false} onActAs={() => undefined} onWhatItCanDo={null} onSignOut={null} switchTo={users} onSwitch={() => undefined} />)
    expect(text(html)).toMatch(/Act as Bob, Approver Carol, Operator Switch to Bob, Approver and Admin Carol, Operator$/)
    expect(html).toContain('aria-label="Switch to Carol, Operator"')
    expect(html).not.toContain('Sign out')
  })

  it('while acting as Carol on a local sign-in, still lists Carol under Switch to, since only signing in as her makes you her', () => {
    const users: DevUser[] = [
      { id: 'alice', display: 'Alice', roles: ['operator', 'admin'] },
      { id: 'carol', display: 'Carol', roles: ['operator'] },
    ]
    const html = renderToStaticMarkup(<PersonMenu id="m" person={ACTING} people={null} failed={false} onActAs={() => undefined} onWhatItCanDo={null} onSignOut={null} switchTo={users} onSwitch={() => undefined} />)
    expect(text(html)).toContain('Back to me Switch to Carol, Operator')
    expect(html).not.toContain('Switch to Alice')
  })

  it('has no Switch to with real sign-in, which has Sign out', () => {
    expect(menu(ALICE)).not.toContain('Switch to')
  })

  it('leaves out what is not built: My notifications', () => {
    expect(menu(ALICE)).not.toContain('My notifications')
  })

  it('leaves Help and tour to the rail’s foot, its one way in (ADR 0081)', () => {
    expect(menu(ALICE, undefined, undefined, () => undefined)).not.toContain('Help and tour')
  })

  it('offers What it can do as a menu item before Act as and Sign out, when the person may open it', () => {
    const html = menu(ALICE, undefined, undefined, () => undefined)
    expect(text(html)).toContain('Operator and Admin What it can do Act as Bob, Approver Carol, Operator Sign out')
    expect(html.match(/role="menuitem"/g)).toHaveLength(4)
    expect(text(menu(ALICE))).not.toContain('What it can do')
  })

  it('offers What it can do on its own, with no Act as and no real sign-in', () => {
    const html = menu(CAROL_ME, null, null, () => undefined)
    expect(html.match(/role="menuitem"/g)).toHaveLength(1)
    expect(text(html)).toMatch(/What it can do$/)
  })

  it('has no Sign out with the dev sign-in', () => {
    expect(menu(ALICE, null, null)).not.toContain('Sign out')
  })
})

const NOW = new Date('2026-12-15T03:00:00Z')

function column(me: Me): string {
  const session = createDevSession({ getItem: () => 'alice', setItem: () => undefined })
  const user = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', user], me)
  queryClient.setQueryData(['capabilities', user], {
    ...capabilities,
    capabilities: capabilities.capabilities.map((capability) => (capability.id === 'approval.switch' ? { ...capability, state: 'ready' } : capability)),
  })
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin={ORIGIN}>
        <MemoryRouter>
          <ApprovalColumn now={NOW}>
            <main>page</main>
          </ApprovalColumn>
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

describe('the acting banner', () => {
  setTeamZone('Asia/Singapore')

  it('says who, what is recorded, and offers Back to me', () => {
    const html = column(ACTING)
    expect(html).toContain('<b>Acting as Carol, Operator.</b>')
    expect(text(html)).toContain('What you do is recorded as Carol, with your name beside it. Back to me')
  })

  it('is not there when nobody is acting', () => {
    expect(column(ALICE)).not.toContain('Acting as')
  })

  it('stacks above the approval line while approval is off, and only an Admin gets the Settings link', () => {
    const acted = { ...(meApprovalOff as Me), real_person: { id: 'alice', display: 'Alice' }, display: 'Bob' }
    const html = column({ ...acted, roles: ['approver'] })
    const acting = html.indexOf('Acting as Bob, Approver.')
    const off = html.indexOf('Approval is off.')
    expect(acting).toBeGreaterThan(-1)
    expect(off).toBeGreaterThan(acting)
    expect(html).toContain('Back to me')
    expect(html).not.toContain('Change it in Settings')
    const admin = column({ ...acted, roles: ['approver', 'admin'] })
    expect(admin).toContain('Back to me')
    expect(admin).toContain('Change it in Settings')
  })
})
