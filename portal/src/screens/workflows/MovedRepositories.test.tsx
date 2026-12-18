import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { UseCaseView } from '../../api/types'
import { MovedRepositories } from './MovedRepositories'

const MOVED: Pick<UseCaseView, 'use_case_id' | 'repositories_moved' | 'repository_moves' | 'renaming'> = {
  use_case_id: 'uc_react',
  repositories_moved: ['facebook/react moved to react/react.'],
  repository_moves: [{ repository: 'facebook/react', moved_to: 'react/react' }],
  renaming: null,
}

function render(useCase: typeof MOVED, operator: boolean): string {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <MovedRepositories useCase={useCase} operator={operator} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const buttons = (html: string) => [...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)].map((m) => text(m[1] ?? ''))

describe('a repository that moved, on its workflow’s page (ADR 0065, amended 18 Dec 2026)', () => {
  it('offers an Operator Use react/react, the one action Needs you leads to, and says what it makes', () => {
    const html = render(MOVED, true)
    expect(text(html)).toBe('facebook/react moved to react/react. It still reads the same repository. Use react/react makes a new version for Deploy to live. Use react/react')
    expect(buttons(html)).toEqual(['Use react/react'])
  })

  it('shows anyone else the words with no button', () => {
    const html = render(MOVED, false)
    expect(text(html)).toBe('facebook/react moved to react/react. It still reads the same repository.')
    expect(buttons(html)).toEqual([])
  })

  it('while the new version waits, says so with no button, since Deploy to live is on the change above', () => {
    const html = render({ ...MOVED, renaming: { change_id: 'chg_01', renames: MOVED.repository_moves ?? [], stage: 'to_deploy', moved_again: false } }, true)
    expect(text(html)).toBe('facebook/react moved to react/react. It still reads the same repository. A new version that reads react/react waits for Deploy to live.')
    expect(buttons(html)).toEqual([])
  })

  it('says nothing for a workflow whose repositories stayed', () => {
    expect(render({ ...MOVED, repositories_moved: [], repository_moves: [] }, true)).toBe('')
  })
})
