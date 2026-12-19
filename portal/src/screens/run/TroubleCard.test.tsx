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
    expect(html).toContain('data-face="orb"')
  })

  it('has no notch, since no stage is drawn for it to point at', () => {
    expect(renderToStaticMarkup(<TroubleCard face="idle">x</TroubleCard>)).not.toContain('data-notch')
  })
})
