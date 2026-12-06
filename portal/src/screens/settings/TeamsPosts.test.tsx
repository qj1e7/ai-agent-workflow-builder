import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { PostsKind, TeamsPostOut, TeamsPostsView } from '../../api/types'
import { TeamsPostsCard } from './TeamsPosts'

const NOW = new Date('2026-12-06T03:00:00Z')
const row = (kind: PostsKind, change: Partial<TeamsPostOut> = {}): TeamsPostOut => ({
  kind,
  state: 'connected',
  from_settings: false,
  flow: 'a1b2',
  channel: kind === 'requests' ? null : 'CODESparks Ops',
  email_to: kind === 'tell' ? ['ana@example.test'] : [],
  connected_by: 'Carol',
  connected_at: '2026-12-06T02:02:00Z',
  renewed_by: null,
  renewed_at: null,
  falls_back: false,
  ...change,
})
const OFF = { state: 'not_connected', flow: null, connected_by: null, connected_at: null } as const
const VIEW: TeamsPostsView = { can_change: true, hosts_named: true, can_keep: true, rows: [row('approvals'), row('tell'), row('requests', { ...OFF, falls_back: true })] }

function draw(view: TeamsPostsView, opened: PostsKind | null = null): string {
  const session = createDevSession({ getItem: () => 'alice', setItem: () => undefined })
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <TeamsPostsCard view={view} now={NOW} opened={opened} />
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').replace(/ ([,.])/g, '$1').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((match) => text(match[1] ?? ''))

describe('Settings, Systems, Teams posts (ADR 0063)', () => {
  it('draws three rows in the sketch’s words, with an Operator’s buttons', () => {
    const html = draw(VIEW)
    const said = text(html)
    expect(said).toContain('Teams posts')
    expect(said).toContain('Approval requests Connected by Carol, today 10:02. Flow …a1b2, posting in CODESparks Ops.')
    expect(said).toContain('Tell posts Connected by Carol, today 10:02. Flow …a1b2, posting in CODESparks Ops. Emails ana@example.test.')
    expect(said).toContain('Team requests Not connected. Team requests go to the approval requests channel.')
    expect(buttons(html)).toEqual(['Change approval requests', 'Disconnect approval requests', 'Change tell posts', 'Disconnect tell posts', 'Connect team requests'])
  })

  it('never fills an address back: the field is write-only and starts empty', () => {
    const html = draw(VIEW, 'tell')
    const address = /<input[^>]*id="teams-address-tell"[^>]*>/.exec(html)?.[0] ?? ''
    expect(address).toContain('type="password"')
    expect(address).toContain('autoComplete="new-password"')
    expect(address).not.toMatch(/value="[^"]/)
    expect(html).toContain('value="CODESparks Ops"')
    expect(html).toContain('ana@example.test</textarea>')
    expect(text(html)).toContain('Paste the address from your flow’s first step.')
    expect(buttons(html)).toContain('Test and save')
  })

  it('shows an Approver who isn’t an Operator the card with no dead button (principle 9)', () => {
    const html = draw({ ...VIEW, can_change: false })
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('Operators connect these.')
  })

  it('offers no Connect or Change while the team’s environment isn’t named, and says who must name it', () => {
    const html = draw({ ...VIEW, hosts_named: false })
    expect(text(html)).toContain('Ask whoever runs the platform to name your Power Automate environment first.')
    expect(buttons(html)).toEqual(['Disconnect approval requests', 'Disconnect tell posts'])
  })

  it('asks for a saved address that can’t be opened to be pasted again', () => {
    const html = draw({ ...VIEW, rows: [row('approvals', { state: 'cant_open', flow: null }), row('tell'), row('requests', OFF)] })
    expect(text(html)).toContain('Can’t open the saved address. Paste it again.')
    expect(buttons(html)[0]).toBe('Paste it again for approval requests')
  })
})
