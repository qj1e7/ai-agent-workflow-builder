import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import { awaitsFirstAnswer } from './queries'

const gone = { queryKey: ['use-case', 'deleted'], queryFn: () => Promise.reject(new Error('404')), retry: false }
/** The same read, with an answer that never comes, so the page can be looked at while it waits. */
const askedAgain = { ...gone, queryFn: () => new Promise<never>(() => undefined) }

describe('a page waits for a read’s first answer only', () => {
  it('waits while nothing has answered yet', () => {
    const page = new QueryObserver(new QueryClient(), gone)
    const stop = page.subscribe(() => undefined)
    expect(awaitsFirstAnswer(page.getCurrentResult())).toBe(true)
    stop()
  })

  it('does not go back to waiting when a part of the page asks again for a workflow that is gone', async () => {
    const client = new QueryClient()
    const page = new QueryObserver(client, gone)
    const stopPage = page.subscribe(() => undefined)
    await expect.poll(() => page.getCurrentResult().isError).toBe(true)
    expect(awaitsFirstAnswer(page.getCurrentResult())).toBe(false)

    const stopPart = new QueryObserver(client, askedAgain).subscribe(() => undefined)
    await expect.poll(() => page.getCurrentResult().isLoading, { message: 'the library says it is loading again' }).toBe(true)
    expect(awaitsFirstAnswer(page.getCurrentResult())).toBe(false)
    stopPart()
    stopPage()
  })
})
