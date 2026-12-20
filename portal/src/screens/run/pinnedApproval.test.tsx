import bob from '@contracts/fixtures/approvals/apr_01JB8.bob.json'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { ApprovalView, RunView } from '../../api/types'
import { sentHere } from './decision'
import { ApprovalNotRead, NEWER_REQUEST_WORDS, NewerRequest } from './RunPage'
import { emptyModel } from './runModel'
import { approvalIdOf, newerApprovalOf } from './useRunStory'

const RUN = { run_id: 'run_01JB8', approval: null } as unknown as RunView
const AT_NEW = { ...emptyModel, approvalId: 'apr_01JB8' }
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

describe('an approval link keeps to its own request (review F01)', () => {
  it('reads the request the link names, not the run’s later one', () => {
    expect(approvalIdOf(RUN, AT_NEW, 'apr_OLD')).toBe('apr_OLD')
    expect(approvalIdOf(RUN, AT_NEW)).toBe('apr_01JB8')
  })

  it('points to the newer request only when the run has asked again', () => {
    expect(newerApprovalOf('apr_OLD', AT_NEW)).toBe('apr_01JB8')
    expect(newerApprovalOf('apr_01JB8', AT_NEW)).toBeNull()
    expect(newerApprovalOf(null, AT_NEW)).toBeNull()
    expect(newerApprovalOf('apr_OLD', emptyModel)).toBeNull()
  })

  it('links the old page to the newer request, with no button to decide', () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <NewerRequest approvalId="apr_01JB8" />
      </MemoryRouter>,
    )
    expect(text(html)).toContain(NEWER_REQUEST_WORDS)
    expect(html).toContain('href="/approvals/apr_01JB8"')
    expect(html).not.toContain('<button')
  })

  it('never shows a decision sent on one request on another', () => {
    const sent = { by: 'bob', approvalId: 'apr_OLD', verdict: 'approve' as const }
    expect(sentHere(sent, 'bob', 'apr_OLD')).toBe(true)
    expect(sentHere(sent, 'bob', (bob as ApprovalView).approval_id)).toBe(false)
    expect(sentHere(sent, 'alice', 'apr_OLD')).toBe(false)
    expect(sentHere(null, 'bob', 'apr_OLD')).toBe(false)
  })
})

describe('a failed read of the request (review F19)', () => {
  it('says loading only while the read goes', () => {
    const html = renderToStaticMarkup(<ApprovalNotRead failed={false} words="" onRetry={() => undefined} />)
    expect(text(html)).toBe('Loading the approval')
    expect(html).toContain('role="status"')
  })

  it('says it could not load the request, with Try again, once the read failed', () => {
    const html = renderToStaticMarkup(<ApprovalNotRead failed words="The platform is not answering." onRetry={() => undefined} />)
    expect(text(html)).toContain('Could not load the approval. The platform is not answering.')
    expect(text(html)).toContain('Try again')
    expect(text(html)).not.toContain('Loading the approval')
    expect(html).toContain('role="alert"')
  })
})
