import { createRef } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { BOX_LIMIT, overLimit, PlannerBox } from './PlannerBox'

const draw = (text: string) =>
  renderToStaticMarkup(<PlannerBox text={text} busy={false} empty={false} problem={null} boxRef={createRef<HTMLTextAreaElement>()} onChange={() => undefined} onSend={() => undefined} />)

describe('a long paste in the Planner’s box (review F22)', () => {
  const pasted = `${'a'.repeat(BOX_LIMIT)} DO NOT POST`

  it('keeps the whole paste, so the end of a request is never cut off silently', () => {
    const html = draw(pasted)
    expect(html).not.toContain('maxlength')
    expect(html).toContain('DO NOT POST')
  })

  it('says by how much it is too long, and marks the box', () => {
    const html = draw(pasted)
    expect(html).toContain('This is 12 characters too long to send. The limit is 2,000.')
    expect(html).toContain('aria-invalid="true"')
  })

  it('counts what is sent, the trimmed words, and says nothing while they fit', () => {
    expect(overLimit(pasted)).toBe(12)
    expect(overLimit(`  ${'a'.repeat(BOX_LIMIT)}  `)).toBe(0)
    expect(draw('a'.repeat(BOX_LIMIT))).not.toContain('too long')
  })
})
