import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import bobSetUp from '../../../../contracts/fixtures/builder/setup-approval.bob.json'
import bobChange from '../../../../contracts/fixtures/builder/setup-approval.change.bob.json'
import draftUseCase from '../../../../contracts/fixtures/builder/use-case.draft.json'
import { ApiProvider } from '../../api/context'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { SetUpApprovalView, UseCaseView } from '../../api/types'
import { SetUpApproval, setUpApprovalPill } from './SetUpApprovalPage'

/**
 * Walkthrough 2, E-13 and G-04: after the yes, Bob's set-up approval said "Set up as a draft." once the workflow was on, and his
 * change approval's pill said "Back on" while the workflow was paused. The page keeps what the approval decided, and says where the
 * workflow stands now from the workflow itself.
 */
const scope = createDevSession(null).cacheScope()
const WORKFLOW = 'uc_01JDRAFTRELEASE'
const workflow = (state: UseCaseView['state']): UseCaseView => ({ ...(draftUseCase as UseCaseView), use_case_id: WORKFLOW, name: 'Release check', state, needs_you: null })

function draw(view: SetUpApprovalView, now: UseCaseView | null): string {
  const queryClient = new QueryClient()
  if (now) queryClient.setQueryData(keys.useCase(scope, now.use_case_id), now)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <SetUpApproval view={view} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

const SET_UP: SetUpApprovalView = {
  ...(bobSetUp as SetUpApprovalView),
  approval: { ...(bobSetUp as SetUpApprovalView).approval, status: 'approved', decided_by: 'Bob' },
  you_can_decide: false,
  set_up: { state: 'set_up', use_case_id: WORKFLOW, words: null },
}
const CHANGE_LIVE: SetUpApprovalView = {
  ...(bobChange as SetUpApprovalView),
  approval: { ...(bobChange as SetUpApprovalView).approval, status: 'approved', decided_by: 'Bob' },
  you_can_decide: false,
  after_yes: { state: 'live', words: 'Version 2 is live.' },
}

describe('a set-up approval after the yes', () => {
  it('keeps what the approval did, and says the workflow is on now once it was turned on', () => {
    const words = text(draw(SET_UP, workflow('on')))
    expect(words).toContain('Approved by Bob. Set up as a draft.')
    expect(words).toContain('Now On')
  })

  it('says it is still a draft while it is one', () => {
    expect(text(draw(SET_UP, workflow('draft')))).toContain('Now Draft')
  })
})

describe('a change’s approval after the yes', () => {
  it('never says the workflow is back on while it is paused', () => {
    const words = text(draw(CHANGE_LIVE, workflow('paused')))
    expect(words).not.toContain('Back on')
    expect(words).toContain('Approved by Bob. Version 2 is live.')
    expect(words).toContain('Now Paused')
  })

  it('wears the approval’s own pill once its version is live, never a state the workflow may have left', () => {
    expect(setUpApprovalPill(CHANGE_LIVE)).toEqual({ label: 'Approved', tone: 'ok' })
  })
})
