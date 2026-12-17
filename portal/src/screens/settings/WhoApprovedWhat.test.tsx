import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import alwaysCarol from '../../../../contracts/fixtures/settings/approval.always.carol.json'
import { createApiClient } from '../../api/client'
import { ApiProvider } from '../../api/context'
import { authorizedFetch, createDevSession } from '../../api/session'
import { fetchDecisionFile } from '../../api/settingsQueries'
import type { ApprovalControlView } from '../../api/types'
import { setTeamZone } from '../workflows/times'
import { ApprovalPanel } from './ApprovalTab'
import { lastThreeMonths, NOT_A_RANGE, rangeProblem, WHO_APPROVED_WHAT } from './WhoApprovedWhat'

afterEach(() => setTeamZone(undefined))

const panel = (youCanChange: boolean) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <ApiProvider session={createDevSession({ getItem: () => 'alice', setItem: () => undefined })} platformFetch={fetch} origin="http://portal.test">
        <ApprovalPanel
          view={{ ...(alwaysCarol as ApprovalControlView), you_can_change: youCanChange }}
          now={new Date('2026-12-16T17:00:00Z')}
          picked={null}
          busy={false}
          problem={undefined}
          onEvent={() => undefined}
          onDecide={() => undefined}
        />
      </ApiProvider>
    </QueryClientProvider>,
  )

describe('who sees the download', () => {
  it('an Admin gets two days and one button, with the last three months picked in the team’s time zone', () => {
    const html = panel(true)
    expect(html).toContain(WHO_APPROVED_WHAT)
    expect([...html.matchAll(/<input[^>]*type="date"[^>]*value="([^"]*)"/g)].map((m) => m[1])).toEqual(['2026-09-17', '2026-12-17'])
    expect(html.match(/Download</g)).toHaveLength(1)
  })

  it('anyone else sees no section, so no button refuses them', () => {
    expect(panel(false)).not.toContain(WHO_APPROVED_WHAT)
    expect(panel(false)).not.toContain('Download<')
  })
})

describe('the days it starts with', () => {
  it.each([
    ['2026-12-16T17:00:00Z', 'Asia/Singapore', '2026-09-17', '2026-12-17'],
    ['2026-12-16T17:00:00Z', 'Europe/London', '2026-09-16', '2026-12-16'],
    ['2026-05-31T04:00:00Z', 'Asia/Singapore', '2026-02-28', '2026-05-31'],
    ['2026-02-10T04:00:00Z', 'Asia/Singapore', '2025-11-10', '2026-02-10'],
  ])('at %s in %s are %s to %s', (now, zone, from, to) => {
    setTeamZone(zone)
    expect(lastThreeMonths(new Date(now))).toEqual({ from, to })
  })
})

describe('two days that are no range', () => {
  it.each([
    ['2026-12-02', '2026-12-01'],
    ['', '2026-12-01'],
    ['2026-12-01', ''],
  ])('%s to %s gets one line and no request', (from, to) => {
    expect(rangeProblem({ from, to })).toBe(NOT_A_RANGE)
  })

  it('one day alone is a range', () => {
    expect(rangeProblem({ from: '2026-12-01', to: '2026-12-01' })).toBeUndefined()
  })
})

const ORIGIN = 'http://portal.test'
const answering = (answer: (url: string) => Response) =>
  createApiClient(
    authorizedFetch(createDevSession(null), (input) => Promise.resolve(answer((input as Request).url)), ORIGIN),
    ORIGIN,
  )

describe('the file', () => {
  it('asks for the two days and keeps the platform’s own name and bytes', async () => {
    const asked: string[] = []
    const bytes = new Uint8Array([0xef, 0xbb, 0xbf, 0x57, 0x68, 0x6f])
    const client = answering((url) => {
      asked.push(url)
      const headers = { 'Content-Type': 'text/csv; charset=utf-8', 'Content-Disposition': 'attachment; filename="who-approved-what-2026-09-17-to-2026-12-17.csv"' }
      return new Response(bytes, { headers })
    })
    const file = await fetchDecisionFile(client, { from: '2026-09-17', to: '2026-12-17' })
    expect(asked).toEqual(['http://portal.test/api/v1/settings/approval/records?from=2026-09-17&to=2026-12-17'])
    expect(file.name).toBe('who-approved-what-2026-09-17-to-2026-12-17.csv')
    expect(new Uint8Array(await file.blob.arrayBuffer())).toEqual(bytes)
  })

  it('a refusal says the platform’s own words', async () => {
    const detail = 'Only an Admin can download who approved what.'
    const client = answering(() => Response.json({ detail }, { status: 403 }))
    await expect(fetchDecisionFile(client, { from: '2026-09-17', to: '2026-12-17' })).rejects.toThrow(detail)
  })
})
