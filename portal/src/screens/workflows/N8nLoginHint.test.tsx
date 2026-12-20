import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import meN8nInvited from '../../../../contracts/fixtures/people/me-n8n.invited.json'
import meN8nReady from '../../../../contracts/fixtures/people/me-n8n.ready.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { MyN8nOut } from '../../api/types'
import { SET_N8N_PASSWORD, SetN8nPasswordAfter } from './N8nLoginHint'

const SET_PASSWORD = meN8nInvited.why_not

/** The refusal line's link, for `problem`, with `/me/n8n` already answered as `mine`. */
function after(problem: string, mine: MyN8nOut): string {
  const session = createDevSession({ getItem: () => 'carol', setItem: () => undefined })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['my-n8n', session.cacheScope()], mine)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <SetN8nPasswordAfter problem={problem} />
      </ApiProvider>
    </QueryClientProvider>,
  )
}

describe('the set-password link after a refusal to open n8n', () => {
  it('follows the refusal that asks for your password, and opens n8n’s own page in a new tab', () => {
    const html = after(SET_PASSWORD, meN8nInvited as MyN8nOut)
    expect(html).toContain(`href="${meN8nInvited.set_password_url}"`)
    expect(html).toContain('target="_blank"')
    expect(html).toContain('rel="noopener noreferrer"')
    expect(html).toContain(`${SET_N8N_PASSWORD}<span class="visually-hidden"> (opens in a new tab)</span>`)
  })

  it('never follows another problem, even while your account waits for its password', () => {
    expect(after('n8n didn’t answer. Try again in a minute.', meN8nInvited as MyN8nOut)).toBe('')
  })

  it('is gone once your account is ready', () => {
    expect(after(SET_PASSWORD, meN8nReady as MyN8nOut)).toBe('')
  })

  it('stays away under Act as: the refusal names the other person, and only they set their password (ADR 0069, section 5)', () => {
    const othersRefusal = 'Carol hasn’t set a password for n8n yet. Only Carol sees the link, on their own row in Settings, People.'
    const yours: MyN8nOut = { ...(meN8nInvited as MyN8nOut), login: 'alice@example.test' }
    expect(after(othersRefusal, yours)).toBe('')
  })
})
