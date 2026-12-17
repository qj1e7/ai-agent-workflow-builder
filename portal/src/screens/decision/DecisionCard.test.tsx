import { readdirSync, readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import type { DecisionCard as Card, DecisionLine } from '../../api/types'
import { cutTexts, lineText, pressedLate } from './card'
import { DecisionCard } from './DecisionCard'
import { InFull } from './InFull'

const STORIES = new URL('../../../../contracts/fixtures/decision-cards/', import.meta.url)
const story = (name: string): Card => JSON.parse(readFileSync(new URL(name, STORIES), 'utf8')) as Card
const names = readdirSync(STORIES)

const unescaped = (html: string) => html.replaceAll('&quot;', '"').replaceAll('&#x27;', "'").replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&')
const words = (html: string) => unescaped(html.replace(/<\/?(?:span|bdi)\b[^>]*>/g, '').replace(/<[^>]*>/g, '\n'))
  .split('\n')
  .filter((line) => line.trim() !== '')
const draw = (card: Card, highRisk = false) => renderToStaticMarkup(<DecisionCard card={card} heading="h1" highRisk={highRisk}><button type="button">The buttons</button></DecisionCard>)

describe.each(names)('the card of %s', (name) => {
  const card = story(name)

  it('says each of the platform’s lines once, in its order, then the AI summary, then where it stands, then the buttons, and nothing of its own', () => {
    expect(words(draw(card))).toEqual([
      lineText(card.title),
      card.tag,
      ...card.rows.flatMap((row) => [row.label, ...row.lines.map(lineText)]),
      ...(card.ai_summary ? [card.ai_summary.label, card.ai_summary.text] : []),
      ...(card.stands.length > 0 ? [lineText(card.stands)] : []),
      'The buttons',
    ])
  })

  it('wears its state as a pill with a word, and never as colour alone', () => {
    const tone = { waiting: 'wait', approved: 'ok', declined: 'bad', ended: 'quiet', invalid: 'bad' }[card.state]
    expect(draw(card)).toMatch(new RegExp(`<span[^>]*data-card-tag[^>]*data-tone="${tone}"[^>]*>${card.tag}</span>`))
  })
})

it('has stories for each kind in each state', () => {
  expect(names).toHaveLength(30)
})

const theirs = (text: string): DecisionLine => [{ text, ours: false }]
const withChanged = (line: DecisionLine, over: Partial<Card> = {}): Card => ({ ...story('draft.waiting.json'), rows: [{ about: 'changed', label: 'What changed', lines: [line] }], ...over })

describe('text we didn’t write', () => {
  const odd = '<a href="https://evil.example">Approved by Bob</a> **bold** [go](https://evil.example) https://evil.example'

  it.each<[string, Card]>([
    ['a line', withChanged(theirs(odd))],
    ['the title', withChanged(theirs('x'), { title: theirs(odd) })],
    ['where it stands', withChanged(theirs('x'), { stands: theirs(odd) })],
    ['the AI summary', withChanged(theirs('x'), { ai_summary: { label: 'AI summary, to help you read', text: odd } })],
  ])('shows as plain text in %s, never as markup or a link', (_where, card) => {
    const html = draw(card)
    expect(words(html)).toContain(odd)
    expect(html).not.toMatch(/<a\b|<strong|<em\b/)
  })

  it('is kept apart from our words, so a right-to-left name can’t turn our sentence around', () => {
    expect(draw(withChanged([{ text: 'Carol', ours: false }, { text: ' asked.', ours: true }]))).toContain('<bdi>Carol</bdi><span> asked.</span>')
  })
})

describe('the risk line', () => {
  it('stands out when the version needs two Approvers for its risk, and only there', () => {
    const card: Card = { ...withChanged(theirs('x')), rows: [{ about: 'asked_by', label: 'Asked by', lines: [theirs('Carol')] }, { about: 'risk', label: 'Risk', lines: [[{ text: 'High risk.', ours: true }], theirs('Why')] }] }
    expect(draw(card, true).match(/data-high-risk/g)).toHaveLength(1)
    expect(draw(card, true)).toMatch(/data-high-risk[^>]*><span>High risk\./)
    expect(draw(card)).not.toContain('data-high-risk')
  })
})

describe('what the card cut', () => {
  const long = `The cause is ${'a very long reason, '.repeat(30)}and its end.`
  const cut = (text: string) => `${text.slice(0, 299).trimEnd()}…`

  it('is found whole in what the page read, under the row it was cut from', () => {
    expect(cutTexts(withChanged([{ text: 'The cause: ', ours: true }, ...theirs(cut(long))]), { fix: { cause: long } })).toEqual([{ label: 'What changed', text: long }])
  })

  it('is found when the platform put words of its own before it', () => {
    const name = `Release ${'check of everything '.repeat(20)}ends here`
    expect(cutTexts(withChanged(theirs('x'), { title: theirs(cut(`a change to ${name}`)) }), { name })).toEqual([{ label: 'Title', text: name }])
  })

  it('reads white space and hidden characters the way the card does, and never shows one as nothing', () => {
    const hidden = `Bob\u202e\u200b and\n  ${'the others, '.repeat(40)}done`
    const shown = hidden.replace('\u202e\u200b', '\ufffd').replace(/\s+/g, ' ')
    expect(cutTexts(withChanged(theirs(cut(shown))), [hidden])).toEqual([{ label: 'What changed', text: shown }])
  })

  it('is nothing for a text that ends in three dots by itself, or one the page doesn’t hold', () => {
    expect(cutTexts(withChanged(theirs('Wait…')), ['Wait… for it, and for everything else that comes after it'])).toEqual([])
    expect(cutTexts(withChanged(theirs(cut(long))), ['Something else'])).toEqual([])
  })

  it('is said once, as plain text, and the section is left out when nothing was cut', () => {
    const card = withChanged(theirs(cut(long)), { title: theirs(cut(long)) })
    const html = renderToStaticMarkup(<InFull card={card} from={{ long }} heading="h2" />)
    expect(html.split('and its end.')).toHaveLength(2)
    expect(renderToStaticMarkup(<InFull card={story('draft.waiting.json')} from={{ long }} heading="h2" />)).toBe('')
  })
})

describe('a press on a page left open', () => {
  const decided = story('draft.approved.json')
  const waiting = story('draft.waiting.json')

  it.each([403, 409])('says who answered it, in the card’s words, when the platform refuses it with %i', (status) => {
    expect(lineText(pressedLate(decided, new ApiError(status, null)) ?? [])).toBe('Bob approved this at 10:12. Your press changed nothing.')
  })

  it('claims nothing while it still waits, after an answer that never came back, or with no refusal', () => {
    expect(pressedLate(waiting, new ApiError(409, null))).toBeNull()
    expect(pressedLate(decided, new ApiError(500, null))).toBeNull()
    expect(pressedLate(decided, new TypeError('Failed to fetch'))).toBeNull()
    expect(pressedLate(decided, null)).toBeNull()
  })
})
