import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import less from '../../../../contracts/fixtures/settings/sign-in.less.json'
import moves from '../../../../contracts/fixtures/settings/sign-in.moves.json'
import hidden from '../../../../contracts/fixtures/settings/system.form.confluence.json'
import offered from '../../../../contracts/fixtures/settings/system.form.confluence-signing-in.json'
import teams from '../../../../contracts/fixtures/settings/system.form.teams.json'
import teamsSaved from '../../../../contracts/fixtures/settings/system.saved.teams.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { SignsInOut, SystemFormOut, SystemOut } from '../../api/types'
import { HANDED_WORDS, ReturnView } from '../../connect/ReturnPage'
import { SigningInView, type SignInStep } from './SigningIn'
import type { Access } from './signIn'
import { SystemFormView } from './SystemForm'

const WAY = offered.ways.find((way) => way.signs_in)?.signs_in as SignsInOut
const SESSION = createDevSession({ getItem: () => 'alice', setItem: () => undefined })
const noop = () => undefined
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ')

function form(shape: unknown, signsIn: boolean, address = 'codesparks.atlassian.net', found: SystemOut | null = null): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={SESSION} platformFetch={fetch} origin="http://portal.test">
        <SystemFormView form={shape as SystemFormOut} values={{ address }} phase={found ? 'pass' : 'edit'} problem={null} checked={null} found={found} onChange={noop} onTest={noop} onDone={noop} onCancel={noop} onBack={undefined} firstField={null} signsIn={signsIn} onSignsIn={noop} />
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

describe('Microsoft Teams, for n8n’s own block', () => {
  const TENANT = '2f6b1c9e-3a47-4d0b-9f11-5c7d8e0a1b23'
  const WAY_IN = teams.ways[0]?.signs_in as SignsInOut

  it('asks for the directory, then offers the one way there is', () => {
    const html = text(form(teams, false, ''))
    expect(html).toContain('Directory (tenant) ID')
    expect(html).not.toContain('Save the app')
    const picked = form(teams, false, TENANT)
    expect(picked).not.toContain('type="radio"')
    expect(text(picked)).toContain('By signing in Only for n8n’s own Teams block')
    expect(text(picked)).toContain('Notices and approval requests don’t use this.')
    expect(text(picked)).toContain('Tested against a stand-in, not yet a real Microsoft account.')
  })

  it('gives each step of the app, the address to copy, and asks when its secret ends', () => {
    const html = form(teams, false, TENANT)
    for (const step of WAY_IN.app_steps) expect(text(html)).toContain(step.replace('&', '&amp;'))
    expect(html).toContain(WAY_IN.returns_to)
    expect(text(html)).toContain('Secret end date')
    expect(text(html)).not.toContain('Day it ends')
    expect(text(html)).toContain('Fill in Client ID first')
    expect(text(view({ at: 'app', busy: false }))).not.toContain('Secret end date')
  })

  it('says what workflows may do there', () => {
    expect(text(view({ at: 'ready' }, null, WAY_IN))).toMatch(/Read Read the names of its teams and channels\. Read and change Also post in a channel\./)
  })

  it('names the directory it found, and not a site', () => {
    const html = text(form(teams, false, TENANT, teamsSaved.system as SystemOut))
    expect(html).toContain(`Directory (tenant) ID: ${TENANT}`)
    expect(html).not.toContain('Site:')
  })
})

describe('each state of a sign-in', () => {
  it('shows the exact address to copy into the app, and hides the secret', () => {
    const html = view({ at: 'app', busy: false })
    expect(html).toContain(WAY.returns_to)
    expect(html).toMatch(/Client secret[^/]*<\/span><\/label><input[^>]*type="password"/)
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
