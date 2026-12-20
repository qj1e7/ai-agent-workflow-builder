import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { Ran } from './Ran'

const items = Array.from({ length: 7 }, (_, index) => ({ key: `OPS-${String(index + 1)}`, title: `Ticket ${String(index + 1)}` }))
const count = (html: string, tag: string): number => html.split(`<${tag}`).length - 1

describe('what a run that read says it did', () => {
  it('leads with what it found, lists five tickets by key and title with the rest on request, then says nothing was changed', () => {
    const html = renderToStaticMarkup(<Ran words={{ lead: 'Found 7 tickets in Jira.', items, where: 'Teams isn’t connected, so nothing was posted.', changed: 'Changed nothing.' }} ending="Changed nothing" />)
    expect(count(html, 'li')).toBe(5)
    expect(html).toContain('<b>OPS-1</b> Ticket 1')
    expect(html).toContain('Show all 7')
    expect(html.indexOf('Found 7 tickets')).toBeLessThan(html.indexOf('OPS-1'))
    expect(html.indexOf('Teams isn’t connected')).toBeLessThan(html.indexOf('Changed nothing.'))
    expect(html).not.toContain('Nothing to write')
  })

  it('has no button for a short list, and falls back to the run’s own ending when it has no change to name', () => {
    const html = renderToStaticMarkup(<Ran words={{ lead: 'Found 2 tickets in Jira.', items: items.slice(0, 2), where: null, changed: null }} ending="May have changed data in another system" />)
    expect(html).not.toContain('<button')
    expect(html).toContain('May have changed data in another system')
  })

  it('does not say again in the page what the status box already says: the lead, or how the run ended', () => {
    const words = { lead: 'Found 7 tickets in Jira.', items: items.slice(0, 2), where: null, changed: 'Changed nothing.' }
    const html = renderToStaticMarkup(<Ran words={words} ending="Changed nothing" leadInBox endingInBox />)
    expect(html).not.toContain('Found 7 tickets')
    expect(html).not.toContain('Changed nothing')
    expect(html).toContain('<b>OPS-1</b> Ticket 1')
  })
})
