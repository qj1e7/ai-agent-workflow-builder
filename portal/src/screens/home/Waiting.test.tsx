import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { STILL_WORKING, STILL_WORKING_MS, Waiting, waitingWords } from './Waiting'

describe('the words while an answer is pending', () => {
  it('P09: starts with dots, then explains the wait and how to keep working without resending', () => {
    expect(waitingWords(0)).toEqual({ shown: null, read: 'Working on it' })
    expect(waitingWords(1999).shown).toBeNull()
    expect(waitingWords(2000).shown).toMatch(/waiting for (a|the) reply/i)
    expect(waitingWords(STILL_WORKING_MS)).toEqual({ shown: STILL_WORKING, read: STILL_WORKING })
    expect(STILL_WORKING).toMatch(/return to Home without resending/)
    expect(STILL_WORKING_MS).toBe(8000)
    expect(STILL_WORKING).not.toContain('step')
  })

  it('mounts a status region with no words, so a screen reader announces them when they arrive, and moves nothing', () => {
    const html = renderToStaticMarkup(<Waiting />)
    expect(html).toMatch(/<p [^>]*role="status"[^>]*><\/p>/)
    expect(html).not.toContain('Working on it')
    expect(html).not.toContain('style=')
  })
})
