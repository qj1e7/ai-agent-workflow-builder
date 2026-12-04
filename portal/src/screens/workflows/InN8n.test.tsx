import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import noSandboxFixture from '../../../../contracts/fixtures/builder/workflow-change.unavailable.json'
import canChangeFixture from '../../../../contracts/fixtures/builder/workflow-change.json'
import free from '../../../../contracts/fixtures/builder/use-case.n8n.json'
import turnedOn from '../../../../contracts/fixtures/builder/use-case.turned-on.json'
import peopleList from '../../../../contracts/fixtures/people/list.json'
import { App } from '../../App'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { Me, PersonOut, WorkflowChangeOut, UseCaseN8nView, UseCaseView } from '../../api/types'
import { EVERY_BLOCK_WORKS } from './n8nChange'
import { opensInN8nAs } from './N8nLoginHint'

const noSandbox = noSandboxFixture as WorkflowChangeOut
const canChange = canChangeFixture as WorkflowChangeOut

const ALICE: Me = { id: 'alice', display: 'Alice', roles: ['operator'], n8n_access: true }
const BOB: Me = { id: 'bob', display: 'Bob', roles: ['approver'] }
const TEAM = (peopleList.people as PersonOut[]).filter((person) => ['alice', 'bob', 'carol'].includes(person.id))
const ON = turnedOn as UseCaseView
const FREE = free as UseCaseN8nView
/** 17:00 in Singapore, on the day Carol opened it at 13:40. */
const NOW = new Date('2026-11-10T09:00:00Z')

interface Setup {
  readonly me?: Me
  readonly view?: UseCaseN8nView | null | Error
  readonly useCase?: UseCaseView
  readonly path?: string
  /** What `/me/n8n` says the n8n login is. Left out, the read has not come back. */
  readonly login?: string | null
  /** What the platform says of a sandbox change. Left out, there is no sandbox n8n. */
  readonly change?: WorkflowChangeOut | null
}

function render({ me = ALICE, view = FREE, useCase = ON, path = `/workflows/${ON.use_case_id}?view=n8n`, login, change = noSandbox }: Setup = {}): string {
  const session = createDevSession(null)
  const scope = session.cacheScope()
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', scope], me)
  if (login !== undefined) queryClient.setQueryData(['n8n-login', scope], login)
  if (change) queryClient.setQueryData(['use-case', scope, useCase.use_case_id, 'change'], change)
  queryClient.setQueryData(['dev-users'], [ALICE, BOB])
  queryClient.setQueryData(['people', scope], TEAM)
  queryClient.setQueryData(['runs', scope], [])
  queryClient.setQueryData(['use-case', scope, useCase.use_case_id], useCase)
  const viewKey = ['use-case', scope, useCase.use_case_id, 'n8n']
  if (view instanceof Error) queryClient.getQueryCache().build(queryClient, { queryKey: viewKey }).setState({ status: 'error', error: view, fetchStatus: 'idle' })
  else if (view) queryClient.setQueryData(viewKey, view)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter initialEntries={[path]}>
          <App now={() => NOW} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const main = (html: string) => /<main[\s\S]*<\/main>/.exec(html)?.[0] ?? ''
const buttons = (html: string) => [...main(html).matchAll(/<(?:button|a)\b[^>]*class="[^"]*_button_[^"]*"[^>]*>([\s\S]*?)<\/(?:button|a)>/g)].map((m) => text(m[1] ?? ''))
const primaries = (html: string) => (main(html).match(/class="[^"]*_primary_[^"]*"/g) ?? []).length
const tabs = (html: string) => [...main(html).matchAll(/<button type="button" aria-pressed="(true|false)">([^<]*)<\/button>/g)].map((m) => `${m[2] ?? ''}${m[1] === 'true' ? ' (shown)' : ''}`)
const COPY = 'Make a sandbox copy to change (opens in a new tab)'

describe('the workflow page’s Summary and In n8n tabs', () => {
  it('shows the two tabs only to someone with n8n access, on Summary unless the address asks for In n8n', () => {
    expect(tabs(render({ path: `/workflows/${ON.use_case_id}` }))).toEqual(['Summary (shown)', 'In n8n'])
    expect(tabs(render())).toEqual(['Summary', 'In n8n (shown)'])
    const bob = render({ me: BOB })
    expect(tabs(bob), 'an Approver never has n8n access').toEqual([])
    expect(text(main(bob)), 'and the address can’t open the tab for them').not.toContain(EVERY_BLOCK_WORKS)
    expect(tabs(render({ me: { ...ALICE, n8n_access: false } }))).toEqual([])
  })

  it('offers nothing that opens the platform’s own n8n, on either tab (ADR 0058, decision 5)', () => {
    for (const path of [`/workflows/${ON.use_case_id}`, `/workflows/${ON.use_case_id}?view=n8n`]) {
      expect(buttons(render({ path })).join(' ')).not.toMatch(/Open in n8n|Take it back/)
    }
  })
})

describe('the In n8n tab', () => {
  it('shows the version in use, the every-block line and the canvas, and no button where there is no sandbox n8n', () => {
    const html = render()
    expect(text(main(html))).toContain('Version 1, published by Carol, ')
    expect(text(main(html))).toContain(EVERY_BLOCK_WORKS)
    expect(main(html)).toContain('<title')
    expect(text(main(html))).toContain('LangGraph release check in n8n: Mon 8:00, Start from the Portal, Read release')
    expect(buttons(html)).toEqual([])
  })

  it('says a draft was saved, not published, with no button', () => {
    const html = render({ useCase: { ...ON, state: 'draft' } })
    expect(text(main(html))).toContain('Version 1, saved as a draft by Carol')
    expect(buttons(html)).toEqual([])
  })

  it('says it is loading until the platform answers', () => {
    expect(text(main(render({ view: null })))).toContain('Loading the workflow in n8n')
  })
})

describe('a workflow with no n8n workflow of its own', () => {
  it('says so at once, without waiting for an answer the platform can only refuse', () => {
    const own = { ...ON, state: 'draft', blocks: [] } as UseCaseView
    const html = text(main(render({ view: null, useCase: own, path: `/workflows/${own.use_case_id}?view=n8n` })))
    expect(html).toContain('This workflow has no n8n workflow of its own yet.')
    expect(html).not.toContain('Loading the workflow in n8n')
  })
})

describe('the n8n login under Make a sandbox copy to change', () => {
  const LOGIN = 'dana.n8ntest@example.test'
  const SENTENCE = `Opens in n8n as ${LOGIN}.`
  const hint = (html: string) => [...main(html).matchAll(/<p class="[^"]*_hint_[^"]*"[^>]*data-n8n-hint[^>]*>([\s\S]*?)<\/p>/g)].map((m) => text(m[1] ?? ''))

  it('is one sentence, kept beside the button’s own words', () => {
    expect(opensInN8nAs(LOGIN)).toBe(SENTENCE)
  })

  it('shows the exact sentence under the button on the In n8n tab', () => {
    expect(hint(render({ login: LOGIN, change: canChange }))).toEqual([SENTENCE])
  })

  it('draws no line, and no half sentence, while the login is unknown, still loading or failed to load', () => {
    for (const html of [render({ change: canChange }), render({ login: null, change: canChange }), render({ login: '', change: canChange })]) {
      expect(buttons(html)).toEqual([COPY])
      expect(hint(html)).toEqual([])
      expect(text(main(html))).not.toMatch(/Opens in n8n as|as null/)
    }
  })

  it('draws no line where there is no button', () => {
    const html = render({ login: LOGIN })
    expect(buttons(html)).toEqual([])
    expect(hint(html)).toEqual([])
  })

  it('wraps a long email inside its box, in the quiet small text', () => {
    const long = `${'a-very-long-name-with-no-break.'.repeat(6)}n8ntest@example.test`
    const html = render({ login: long, change: canChange })
    expect(hint(html)).toEqual([`Opens in n8n as ${long}.`])
    const css = readFileSync(new URL('./N8nLoginHint.module.css', import.meta.url), 'utf8')
    expect(css).toMatch(/\.hint\s*{[^}]*overflow-wrap:\s*anywhere/)
    expect(css).toMatch(/\.wrap\s*{[^}]*min-width:\s*0/)
  })
})

describe('the In n8n tab with a sandbox n8n', () => {
  it('has Make a sandbox copy to change as its one main button', () => {
    const html = render({ change: canChange })
    expect(buttons(html)).toEqual([COPY])
    expect(primaries(html)).toBe(1)
    expect(text(main(html))).toContain('The live version keeps running until you deploy the copy.')
  })

  it('says the live version keeps running only while the workflow is on', () => {
    const html = render({ change: canChange, useCase: { ...ON, state: 'paused' } })
    expect(buttons(html)).toEqual([COPY])
    expect(text(main(html))).not.toContain('keeps running')
  })

  it('draws nothing to open while the platform has not said whether there is a sandbox', () => {
    const html = render({ change: null })
    expect(buttons(html)).toEqual([])
  })
})
