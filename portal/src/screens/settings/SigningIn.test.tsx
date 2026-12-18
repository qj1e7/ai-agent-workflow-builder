import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import less from '../../../../contracts/fixtures/settings/sign-in.less.json'
import moves from '../../../../contracts/fixtures/settings/sign-in.moves.json'
import hidden from '../../../../contracts/fixtures/settings/system.form.confluence.json'
import offered from '../../../../contracts/fixtures/settings/system.form.confluence-signing-in.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { SignsInOut, SystemFormOut } from '../../api/types'
import { HANDED_WORDS, ReturnView } from '../../connect/ReturnPage'
import { SigningInView, type SignInStep } from './SigningIn'
import type { Access } from './signIn'
import { SystemFormView } from './SystemForm'

const WAY = offered.ways.find((way) => way.signs_in)?.signs_in as SignsInOut
const SESSION = createDevSession({ getItem: () => 'alice', setItem: () => undefined })
const noop = () => undefined
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ')

function form(shape: unknown, signsIn: boolean, address = 'codesparks.atlassian.net'): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={SESSION} platformFetch={fetch} origin="http://portal.test">
        <SystemFormView form={shape as SystemFormOut} values={{ address }} phase="edit" problem={null} checked={null} found={null} onChange={noop} onTest={noop} onDone={noop} onCancel={noop} onBack={undefined} firstField={null} signsIn={signsIn} onSignsIn={noop} />
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const view = (step: SignInStep, problem: string | null = null, way = WAY, access: Access = 'read') =>
  renderToStaticMarkup(<SigningInView way={way} systemName="Confluence" step={step} problem={problem} now={new Date(way.app_set_at ?? 0)} access={access} onAccess={noop} onSaveApp={noop} onChangeApp={noop} onStart={noop} onStop={noop} onKeep={noop} onMove={noop} />)

describe('the choice of signing in', () => {
  it('is not there while the platform does not offer it', () => {
    const html = form(hidden, true)
    expect(html).not.toContain('type="radio"')
    expect(text(html)).not.toMatch(/sign(ing)? in/i)
    expect(html).toContain('Client secret')
  })

  it('comes after the service account, which stays the one picked first', () => {
    const html = form(offered, false)
    expect(text(html)).toMatch(/With a service account.*By signing in/)
    expect([...html.matchAll(/type="radio"[^>]*/g)].map((m) => m[0].includes('checked'))).toEqual([true, false])
    expect(text(html)).not.toContain('What workflows may do')
    expect(text(html)).not.toContain('Sign in with Atlassian')
  })

  it('asks for no key once picked, and is not there at any other address', () => {
    const html = form(offered, true)
    expect(text(html)).toContain('Sign in with Atlassian')
    expect(text(html)).toContain('never your own')
    expect(text(html)).toContain('Tested against a stand-in, not yet a real Atlassian site.')
    expect(html).not.toContain('type="password"')
    expect(text(form(offered, true, 'wiki.codesparks.example'))).not.toContain('Sign in with')
  })
})

describe('each state of a sign-in', () => {
  it('shows the exact address to copy into the app, and hides the secret', () => {
    const html = view({ at: 'app', busy: false })
    expect(html).toContain(WAY.returns_to)
    expect(html).toMatch(/Client secret<\/label><input[^>]*type="password"/)
  })

  it('offers one thing to do, and says what went wrong before', () => {
    const html = view({ at: 'ready' }, 'This sign-in can’t be used. Start again.')
    expect(html).toContain('role="alert"')
    expect(text(html)).toContain('The app was set up by')
  })

  it('opens the page again with no Referer and no way back to this tab', () => {
    const html = view({ at: 'waiting', page: 'https://auth.atlassian.com/authorize?state=s' })
    expect(html).toContain('rel="noopener noreferrer"')
    expect(text(html)).toContain('Stop waiting')
  })

  it('offers Read or Read and change, and starts at Read', () => {
    const picked = (html: string) => [...html.matchAll(/type="radio"[^>]*/g)].map((m) => m[0].includes('checked'))
    expect(text(form(offered, true))).toMatch(/What workflows may do Read Read pages and spaces\. Read and change Also add and edit pages\./)
    expect(picked(view({ at: 'ready' }))).toEqual([true, false])
    expect(picked(view({ at: 'ready' }, null, WAY, 'read_and_change'))).toEqual([false, true])
    const changing = { ...offered, ways: offered.ways.map((way) => (way.signs_in ? { ...way, signs_in: { ...way.signs_in, may_change: true } } : way)) }
    expect(picked(form(offered, true)).slice(-2)).toEqual([true, false])
    expect(picked(form(changing, true)).slice(-2)).toEqual([false, true])
  })

  it('asks before a sign-in that can do less is used, and names what pauses', () => {
    const html = text(view({ at: 'asks', state: 's', moves: less.moves, busy: false }))
    expect(html).toContain('Use a sign-in that can do less? It can only read pages and spaces. This pauses a live workflow until it is deployed again: Weekly support summary')
  })

  it('asks before another account is used, and says what pauses', () => {
    const html = text(view({ at: 'asks', state: 's', moves: moves.moves, busy: false }))
    expect(html).toContain('instead of Workflow builder? This pauses these live workflows until each is deployed again: Release notes page Weekly support summary')
    expect(html).toContain('Keep the old one')
    expect(html).toContain('Use Support bot')
  })
})

it('the other tab says in one line what became of the answer', () => {
  expect(text(renderToStaticMarkup(<ReturnView handed="nobody" />))).toContain(HANDED_WORDS.nobody)
})
