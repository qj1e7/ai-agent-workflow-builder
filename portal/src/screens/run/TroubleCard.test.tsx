import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { TroubleCard } from './TroubleCard'

const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()

describe("the AI troubleshooter's card under a stop", () => {
  it('names the troubleshooter above its answers and keeps the answers and buttons it is given', () => {
    const html = renderToStaticMarkup(
      <TroubleCard face="idle">
        <p>the answers</p>
        <button type="button">Retry</button>
      </TroubleCard>,
    )
    expect(text(html)).toMatch(/^AI troubleshooter the answers Retry$/)
    expect(html, 'the blue robot, as Direction B draws the troubleshooter').toContain('viewBox="0 0 64 64"')
  })

  it('has no notch, since no stage is drawn for it to point at', () => {
    expect(renderToStaticMarkup(<TroubleCard face="idle">x</TroubleCard>)).not.toContain('data-notch')
  })
})
