import { describe, expect, it } from 'vitest'
import { statusWordsOf, withFound } from './runHead'
import { factsOf } from './words'

const nameOf = (id: string) => (id === 'bob' ? 'Bob' : id)

describe('what the status box says under its heading', () => {
  it('says what a finished run did, in a sentence, so the box never holds only Done', () => {
    const words = statusWordsOf(factsOf('succeeded', { count: 1, refs: ['MOCK-142'], approvedBy: ['bob'] }), nameOf)
    expect(words).toEqual({ heading: 'Done', line: 'MOCK-142 created, approved by Bob.', tone: 'ok' })
  })

  it('puts what a read found in the box in place of that sentence, and keeps it as it was when nothing was found', () => {
    const base = statusWordsOf(factsOf('succeeded', { count: 0 }), nameOf)
    expect(withFound(base, 'React v19.3.1 is out (15 Oct).').line).toBe('React v19.3.1 is out (15 Oct).')
    expect(withFound(base, null)).toBe(base)
  })
})
