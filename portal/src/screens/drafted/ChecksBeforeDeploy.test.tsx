import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import checks from '../../../../contracts/fixtures/builder/drafted.checks.json'
import notFound from '../../../../contracts/fixtures/builder/drafted.check-not-found.json'
import writes from '../../../../contracts/fixtures/builder/drafted.check-writes.json'
import question from '../../../../contracts/fixtures/builder/drafted.question.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { DraftedWorkflowView, Me } from '../../api/types'
import { ChecksBeforeDeploy, checksShown, SystemFix } from './ChecksBeforeDeploy'

const CHECKS = checks as DraftedWorkflowView
const NOT_FOUND = notFound as DraftedWorkflowView
const OPERATOR: Me = { id: 'alice', display: 'Alice', roles: ['operator', 'admin'], on_list: true }
const APPROVER: Me = { id: 'bob', display: 'Bob', roles: ['approver'], on_list: true }

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))

function render(view: DraftedWorkflowView, me: Me): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  queryClient.setQueryData(['me', session.cacheScope()], me)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ChecksBeforeDeploy view={view} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

function fix(open: boolean, me: Me = OPERATOR): string {
  const session = createDevSession({ getItem: () => me.id, setItem: () => undefined })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  const check = CHECKS.checks![1]!
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <SystemFix check={check} admin={me.roles.includes('admin')} open={open} onToggle={() => undefined} onCancel={() => undefined} onDone={() => undefined} />
      </ApiProvider>
    </QueryClientProvider>,
  )
}

describe('Checks before deploy', () => {
  it('lists each line with a mark that has a name, the found ones and the failing ones', () => {
    const html = render(CHECKS, OPERATOR)
    expect(text(html)).toContain('Checks before deploy')
    expect(html).toContain('aria-label="Checks before deploy"')
    expect(html).toContain('aria-label="Found"')
    expect(html).toContain('aria-label="Not added"')
    expect(text(html)).toContain('GitHub repository langchain-ai/langgraph found')
    expect(text(html)).toContain('Slack isn’t added yet, so the workflow can’t reach it.')
  })

  it('gives an Operator a button that adds the system, closed until pressed', () => {
    const html = render(CHECKS, OPERATOR)
    expect(buttons(html)).toEqual(['Add Slack'])
    expect(html).toMatch(/aria-expanded="false"[^>]*>Add Slack/)
    expect(text(html)).not.toContain('Let’s add it.')
  })

  it('opens the form inline under the button, with its lead line, when the button is pressed', () => {
    const html = fix(true)
    expect(html).toMatch(/aria-expanded="true"[^>]*>Add Slack/)
    expect(text(html)).toContain('Slack isn’t added yet. Let’s add it.')
    expect(text(html)).toContain('Asking n8n what it needs')
    const fixing = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
          <SystemFix check={{ ...CHECKS.checks![1]!, state: 'not_working' }} admin open onToggle={() => undefined} onCancel={() => undefined} onDone={() => undefined} />
        </ApiProvider>
      </QueryClientProvider>,
    )
    expect(text(fixing)).toContain('Slack isn’t working. Let’s fix it.')
  })

  it('says who can add it to anyone else, and shows no button', () => {
    const html = render(CHECKS, APPROVER)
    expect(buttons(html)).toEqual([])
    expect(text(html)).toContain('Admins add, update and fix systems.')
    const operatorOnly = render(CHECKS, { ...OPERATOR, roles: ['operator'] })
    expect(buttons(operatorOnly)).toEqual([])
  })

  it('says Fix for a system that is not working', () => {
    const view = { ...CHECKS, checks: [{ state: 'not_working' as const, words: 'Slack isn\'t working.', system: 'Slack', system_id: 'slack', setting: null }] }
    expect(buttons(render(view, OPERATOR))).toEqual(['Fix Slack'])
  })

  it('offers no button where the form cannot help, and no words for it', () => {
    const view = { ...CHECKS, checks: [{ state: 'not_added' as const, words: 'Slack isn’t added yet.', system: 'Slack', system_id: null, setting: null }] }
    expect(buttons(render(view, OPERATOR))).toEqual([])
  })

  it('offers the setting’s own choices and a link for a place that was not found', () => {
    const html = render(NOT_FOUND, OPERATOR)
    expect(html).toContain('aria-label="Not found"')
    expect(text(html)).toContain('GitHub repository langchain-ai/langgraph not found. Pick one of these.')
    expect(buttons(html)).toEqual(expect.arrayContaining(['langchain-ai/langgraph', 'Type one', 'Paste a link']))
  })

  it('says only what failed while a question is open, and every line otherwise', () => {
    expect(checksShown(CHECKS)).toHaveLength(2)
    const asking = { ...CHECKS, question: 'run_time' }
    expect(checksShown(asking).map((check) => check.state)).toEqual(['not_added'])
    expect(render({ ...asking, checks: [CHECKS.checks![0]!] }, OPERATOR)).toBe('')
  })

  it('says nothing on a card that is not a draft to deploy, or has no checks', () => {
    expect(render({ ...CHECKS, state: 'deployed' }, OPERATOR)).toBe('')
    expect(render({ ...(question as DraftedWorkflowView), checks: [] }, OPERATOR)).toBe('')
  })

  it('marks a repository that moved as found, in the words the check gives', () => {
    const moved = { state: 'passed' as const, words: 'facebook/react moved to react/react.', system: 'GitHub', system_id: null, setting: null }
    const html = render({ ...CHECKS, checks: [moved] }, OPERATOR)
    expect(html).toContain('aria-label="Found"')
    expect(text(html)).toContain('facebook/react moved to react/react.')
    expect(buttons(html)).toEqual([])
  })

  it('writes a line with no answer as words alone', () => {
    const view = { ...CHECKS, checks: [{ state: 'no_answer' as const, words: 'Jira did not answer.', system: 'Jira', system_id: 'jira', setting: null }] }
    const html = render(view, OPERATOR)
    expect(html).toContain('aria-label="No answer"')
    expect(buttons(html)).toEqual([])
  })

  it('writes a write that no longer fits in the API’s words, and passes one that isn’t checked', () => {
    const view = writes as DraftedWorkflowView
    const html = render(view, OPERATOR)
    expect(html).toContain('aria-label="Doesn’t fit"')
    expect(html).toContain('<b>Jira project MOCK now needs Component/s on new tickets.</b>')
    expect(html).toContain('aria-label="Not checked"')
    expect(text(html)).toContain('Not checked. This Jira is older than 8.4, so it can’t say what a new ticket needs.')
    expect(buttons(html)).toEqual([])
    expect(checksShown({ ...view, question: 'run_time' }).map((check) => check.state)).toEqual(['doesnt_fit'])
  })
})
