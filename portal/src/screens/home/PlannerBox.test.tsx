import { createRef } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { BOX_LIMIT, overLimit, PlannerBox } from './PlannerBox'

const draw = (text: string) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <PlannerBox text={text} busy={false} empty={false} problem={null} boxRef={createRef<HTMLTextAreaElement>()} onChange={() => undefined} onSend={() => undefined} />
    </MemoryRouter>,
  )

const drawFoot = (canDoPath: string | null) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <PlannerBox text="" busy={false} empty problem={null} boxRef={createRef()} onChange={() => undefined} onSend={() => undefined} onExamples={() => undefined} canDoPath={canDoPath} />
    </MemoryRouter>,
  )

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

  it.each([1999, 2000, 2001])('P12: counts %i Unicode code points like the API and keeps the original paste', (count) => {
    const words = 'a'.repeat(count - 1) + '🛠'
    const html = draw(words)
    expect(html).toContain(words)
    expect(overLimit('  ' + words + '\n')).toBe(Math.max(count - 2000, 0))
    expect(html.includes('aria-invalid="true"')).toBe(count > 2000)
  })
})

describe('the Planner box foot', () => {
  it('links What it can do beside Examples, for someone who may open it', () => {
    expect(drawFoot('/what-it-can-do')).toMatch(/Examples<\/button><a[^>]*href="\/what-it-can-do"[^>]*>What it can do<\/a>/)
  })

  it('leaves the link out for someone the page would send back Home', () => {
    expect(drawFoot(null)).not.toContain('What it can do')
  })
})
