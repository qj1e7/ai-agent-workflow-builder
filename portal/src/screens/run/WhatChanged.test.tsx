import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import changed from '@contracts/fixtures/troubleshooting/what-changed.changed.json'
import neverWorked from '@contracts/fixtures/troubleshooting/what-changed.never-worked.json'
import nothingRecorded from '@contracts/fixtures/troubleshooting/what-changed.nothing-recorded.json'
import unknown from '@contracts/fixtures/troubleshooting/what-changed.unknown.json'
import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { WhatChangedView } from '../../api/types'
import { ABOUT_THE_VERSION, CHECKING, COULD_NOT_READ, NOT_CHECKED, WHAT_CHANGED, WhatChanged } from './WhatChanged'

const RUN = 'run_01JB9'
const CHANGED = changed as WhatChangedView

type Answer = { found: WhatChangedView } | { error: Error } | 'not read yet'

async function draw(answer: Answer, { as = 'alice', attempt = 0, readAt = 0 } = {}): Promise<string> {
  const session = createDevSession({ getItem: () => as, setItem: () => undefined })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
  const queryKey = ['what-changed', session.cacheScope(), RUN, readAt]
  if (answer !== 'not read yet') await queryClient.prefetchQuery({ queryKey, queryFn: () => ('found' in answer ? Promise.resolve(answer.found) : Promise.reject(answer.error)) })
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
        <WhatChanged runId={RUN} attempt={attempt} />
      </ApiProvider>
    </QueryClientProvider>,
  )
}

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const folds = (html: string) => [...html.matchAll(/<details[^>]*><summary>(.*?)<\/summary>(.*?)<\/details>/g)].map((match) => [match[1], text(match[2] ?? '')])
const unfolded = (html: string) => text(html.replace(/<details.*?<\/details>/g, ''))

describe('what changed since the workflow last worked (#516)', () => {
  it('says a new version, a changed connection and different input, then when it last worked', async () => {
    const html = await draw({ found: CHANGED })
    expect(unfolded(html)).toBe(
      [
        WHAT_CHANGED,
        'Version 5 went live on 3 Nov, 16:10. Carol deployed it.',
        'Jira’s key was renewed on 3 Nov, 17:30, by Alice, acting as Carol.',
        '“Read release” passed on no records. Last time it passed on 14.',
        'It last worked on 3 Nov, 09:00.',
      ].join(' '),
    )
  })

  it.each(CHANGED.changes.map((change) => [change.kind, change] as const))('says a change of the kind %s on its own', async (_, change) => {
    const html = await draw({ found: { ...CHANGED, changes: [change] } })
    expect(unfolded(html)).toBe(`${WHAT_CHANGED} ${change.words} It last worked on 3 Nov, 09:00.`)
  })

  it('folds how the version’s steps differ, closed', async () => {
    const html = await draw({ found: CHANGED })
    expect(folds(html)).toEqual([[ABOUT_THE_VERSION, 'Added “Newer than ours?”.']])
    expect(html).not.toMatch(/<details[^>]* open/)
  })

  it('says nothing recorded changed and where to look next', async () => {
    const html = await draw({ found: nothingRecorded as WhatChangedView })
    expect(text(html)).toBe(`${WHAT_CHANGED} Nothing we record changed since it last worked on 3 Nov, 09:00. Check the other system next.`)
  })

  it('says what it couldn’t check in the open when it found no change, and never that nothing changed', async () => {
    const html = await draw({ found: unknown as WhatChangedView })
    expect(folds(html)).toEqual([])
    expect(text(html)).toContain('but we couldn’t check everything.')
    expect(text(html)).toContain(unknown.not_checked[0])
    expect(text(html)).not.toContain('Nothing we record changed')
  })

  it('folds what it couldn’t check beside a change it found', async () => {
    const html = await draw({ found: { ...CHANGED, not_checked: unknown.not_checked } })
    expect(folds(html)).toContainEqual([NOT_CHECKED, unknown.not_checked.join(' ')])
  })

  it('says a workflow never worked', async () => {
    expect(text(await draw({ found: neverWorked as WhatChangedView }))).toBe(`${WHAT_CHANGED} This workflow hasn’t worked yet, so there’s no earlier run to compare.`)
  })

  it('has no button, so the stop keeps its one main button', async () => {
    expect(await draw({ found: CHANGED })).not.toContain('<button')
  })

  it('reads the same for an Operator and an Approver', async () => {
    const [operator, approver] = await Promise.all([draw({ found: CHANGED }, { as: 'alice' }), draw({ found: CHANGED }, { as: 'bob' })])
    expect(approver).toBe(operator)
  })

  it('says it is checking until the answer is in, and reads again once a retry stopped', async () => {
    expect(text(await draw('not read yet'))).toBe(`${WHAT_CHANGED} ${CHECKING}`)
    expect(text(await draw({ found: CHANGED }, { attempt: 1, readAt: 0 }))).toBe(`${WHAT_CHANGED} ${CHECKING}`)
  })

  it('says it couldn’t check when the platform didn’t answer', async () => {
    expect(text(await draw({ error: new ApiError(503, null) }))).toBe(`${WHAT_CHANGED} ${COULD_NOT_READ}`)
  })

  it.each([404, 409])('shows nothing for a run that has nothing to compare (%i)', async (status) => {
    expect(await draw({ error: new ApiError(status, null) })).toBe('')
  })
})
