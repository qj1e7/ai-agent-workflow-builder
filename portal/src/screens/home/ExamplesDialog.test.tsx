import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ExamplesDialog, EXAMPLES_TITLE } from './ExamplesDialog'
import { APPROVER_SUGGESTIONS, type Suggestion } from './home'

const draw = (examples: readonly Suggestion[]) => renderToStaticMarkup(<ExamplesDialog examples={examples} onPick={() => {}} onClose={() => {}} />)
const rowsOf = (html: string) => [...html.matchAll(/<li><button type="button"[^>]*>.*?<span[^>]*>([^<]+)<\/span>/g)].map((match) => match[1])

describe('the box’s Examples list', () => {
  const html = draw(APPROVER_SUGGESTIONS)

  it('is a dialog named Try the Planner, that says picking one asks the Planner, with a Close button', () => {
    expect(html).toMatch(/^<dialog[^>]*aria-labelledby="([^"]+)"/)
    const label = /aria-labelledby="([^"]+)"/.exec(html)?.[1]
    expect(html).toContain(`<h2 id="${label}">${EXAMPLES_TITLE}</h2>`)
    expect(html).toContain('Picking one sends it to the Planner now. What you typed stays in the box.')
    expect(html).toMatch(/<button[^>]*>Close<\/button>/)
  })

  it('draws each example as its own button, in the order given', () => {
    expect(rowsOf(html)).toEqual(APPROVER_SUGGESTIONS.map((example) => example.label))
  })
})
