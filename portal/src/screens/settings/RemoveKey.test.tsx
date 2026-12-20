import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { RemoveAsk } from './RemoveKey'

const noop = () => undefined
const NOTE = 'The key still works at Jira until someone revokes it there.'
const ask = (pauses: string[]) =>
  renderToStaticMarkup(<RemoveAsk systemName="Jira" asks={{ pauses, notes: [NOTE], yes: 'a-mark' }} busy={false} onKeep={noop} onYes={noop} />)
    .replace(/<[^>]*>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

describe('the question before a key is removed', () => {
  it('names each live workflow that pauses, what still works after, and puts the yes last', () => {
    expect(ask(['React release check', 'Quarterly access review'])).toBe(`Remove Jira’s key? This pauses these live workflows until each is deployed again: React release check Quarterly access review ${NOTE} Keep the key Remove Jira’s key`)
  })

  it('keeps Keep the key from dismissing a removal already sent (F17)', () => {
    const html = renderToStaticMarkup(<RemoveAsk systemName="Jira" asks={{ pauses: [], notes: [], yes: 'a-mark' }} busy onKeep={noop} onYes={noop} />)
    expect(html).toMatch(/<button[^>]*aria-disabled="true"[^>]*>Keep the key/)
  })

  it('also asks when no live workflow uses it', () => {
    expect(ask([])).toBe(`Remove Jira’s key? No live workflow pauses. ${NOTE} Keep the key Remove Jira’s key`)
  })
})
