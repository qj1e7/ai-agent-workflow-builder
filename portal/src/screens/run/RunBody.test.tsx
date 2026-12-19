import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { RunBody } from './RunBody'

const html = () => renderToStaticMarkup(<RunBody top={<s data-top />} steps={<i data-steps-here />} rest={<u data-rest />} />)

describe('the run page body keeps one shape', () => {
  it('goes in the order: status and decision, the Steps list, the details', () => {
    const markup = html()
    expect(markup.indexOf('data-top')).toBeLessThan(markup.indexOf('data-steps-here'))
    expect(markup.indexOf('data-steps-here')).toBeLessThan(markup.indexOf('data-rest'))
  })
})
