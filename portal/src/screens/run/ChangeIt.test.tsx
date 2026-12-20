import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import offered from '../../../../contracts/fixtures/builder/workflow-change.json'
import unavailable from '../../../../contracts/fixtures/builder/workflow-change.unavailable.json'
import { ApiProvider } from '../../api/context'
import { keys } from '../../api/queries'
import { createDevSession } from '../../api/session'
import type { WorkflowChangeOut } from '../../api/types'
import { ChangeIt } from './ChangeIt'

/**
 * Walk 8: on a code error "Change it" landed on the workflow page, whose main button was "Open the run". It now is the step that
 * changes the code: the sandbox copy of the version in use, the workflow page's own change flow.
 */
const scope = createDevSession(null).cacheScope()

function draw(offer: WorkflowChangeOut | null, primary = true, orElse?: React.ReactNode): string {
  const queryClient = new QueryClient()
  if (offer) queryClient.setQueryData(keys.useCaseChange(scope, 'uc_1'), offer)
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={createDevSession(null)} platformFetch={fetch} origin="http://portal.test">
        <MemoryRouter>
          <ChangeIt useCaseId="uc_1" primary={primary} orElse={orElse} />
        </MemoryRouter>
      </ApiProvider>
    </QueryClientProvider>,
  )
}
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

describe('Change it on a run that stopped', () => {
  it('opens the sandbox copy of the version in use, and links nowhere', () => {
    const html = draw(offered as WorkflowChangeOut)
    expect(text(html)).toContain('Change it')
    expect(html).toContain('<button')
    expect(html).not.toContain('href="/workflows/uc_1"')
  })

  it('is the page’s main button only when it leads', () => {
    expect(draw(offered as WorkflowChangeOut, true)).toMatch(/class="[^"]*primary/)
    expect(draw(offered as WorkflowChangeOut, false)).not.toMatch(/class="[^"]*primary/)
  })

  it('draws no button until the platform says whether a copy can be made', () => {
    expect(draw(null)).toBe('')
  })

  it('opens the workflow, plainly, where no sandbox copy can be made', () => {
    const html = draw(unavailable as WorkflowChangeOut)
    expect(html).toContain('href="/workflows/uc_1"')
    expect(text(html)).toContain('Open the workflow')
    expect(html).not.toContain('<button')
  })

  it('offers the hand-off to support beside it where no sandbox copy can be made, since the workflow page changes only the schedule', () => {
    const html = draw(unavailable as WorkflowChangeOut, true, <button type="button">Report to support</button>)
    expect(text(html)).toContain('Open the workflow')
    expect(text(html)).toContain('Report to support')
  })

  it('keeps the hand-off out while the sandbox copy can change the step', () => {
    const html = draw(offered as WorkflowChangeOut, true, <button type="button">Report to support</button>)
    expect(text(html)).not.toContain('Report to support')
  })
})
