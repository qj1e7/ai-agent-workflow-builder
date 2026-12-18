import { readdirSync, readFileSync } from 'node:fs'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import type { DecisionCard as Card, DecisionLine } from '../../api/types'
import { lineText, pressedLate } from './card'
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

it('has stories for each kind in each state, and one for a change after an approval', () => {
  expect(names).toHaveLength(31)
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
  const same = 'Both start with these words. '.repeat(20)
  const only = `${same}It only reads.`
  const deletes = `${same}It deletes every account.`
  const cutFrom = (full: string): DecisionLine => [{ text: `${full.slice(0, 299).trimEnd()}…`, ours: false, full }]
  const inFull = (card: Card) => renderToStaticMarkup(<InFull card={card} heading="h2" />)
  const withRows = (rows: Card['rows'], over: Partial<Card> = {}): Card => ({ ...story('draft.waiting.json'), rows, ...over })

  it('shows whole, each of two that start alike, though nothing else on the page holds either', () => {
    const card = withRows([{ about: 'changed', label: 'What changed', lines: [cutFrom(only), cutFrom(deletes)] }])
    expect(words(inFull(card))).toEqual(['In full', 'What changed', only, 'What changed', deletes])
  })

  it('shows one that is cut in two places in both, each under its own label', () => {
    const card = withRows([{ about: 'risk', label: 'Risk', lines: [cutFrom(only)] }], { title: cutFrom(only), stands: cutFrom(only) })
    expect(words(inFull(card))).toEqual(['In full', 'Title', only, 'Risk', only, 'Where it stands', only])
  })

  it('shows each cut text of one line', () => {
    const card = withRows([{ about: 'risk', label: 'Risk', lines: [[...cutFrom(only), { text: ' and ', ours: true }, ...cutFrom(deletes)]] }])
    expect(words(inFull(card))).toEqual(['In full', 'Risk', only, 'Risk', deletes])
  })

  it('is plain text, never markup or a link', () => {
    const odd = `<a href="https://evil.example">Approved by Bob</a> [go](https://evil.example) ${same}`
    const html = inFull(withRows([{ about: 'risk', label: 'Risk', lines: [cutFrom(odd)] }]))
    expect(html).not.toMatch(/<a\b/)
    expect(unescaped(html)).toContain(`<bdi>${odd}</bdi>`)
  })

  it('is left out when nothing was cut, also for a text that ends in three dots by itself', () => {
    expect(inFull(story('draft.waiting.json'))).toBe('')
    expect(inFull(withChanged(theirs('Wait…')))).toBe('')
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
