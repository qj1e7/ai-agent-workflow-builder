import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import forAlice from '../../../../contracts/fixtures/settings/unanswered.alice.json'
import forCarol from '../../../../contracts/fixtures/settings/unanswered.carol.json'
import type { NobodyAnswersView } from '../../api/types'
import { backupSaved, NobodyAnswersPanel, nobodyWords, SAVED } from './NobodyAnswers'

const draw = (view: unknown, said = '') =>
  renderToStaticMarkup(<NobodyAnswersPanel view={view as NobodyAnswersView} busy={false} said={said} problem={undefined} onWait={() => undefined} onBackup={() => undefined} />)
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
const SENTENCE =
  'After 4 working hours with no answer, the platform reminds the Approvers and asks Dave too. It reminds them once more 4 working hours before the request ends. An unanswered request is never approved.'

describe('when nobody answers (ADR 0076, section 7)', () => {
  it('lets an Admin pick the wait and tick the backups among the Approvers', () => {
    const html = draw(forAlice, SAVED.backupTold)
    expect(text(html)).toBe(
      `When nobody answers Remind after 2 working hours 4 working hours 1 working day Backup Approvers Alice Bob Dave ${SENTENCE} Saved. The other Admins are told.`,
    )
    expect([...html.matchAll(/<input[^>]*checked=""[^>]*>/g)].map(([input]) => /type="(\w+)"/.exec(input)?.[1])).toEqual(['radio', 'checkbox'])
  })

  it('says the other Admins are told only when there are others', () => {
    const admin = { admin: true }
    const approver = { admin: false }
    expect(backupSaved([admin, approver, admin])).toBe('Saved. The other Admins are told.')
    expect(backupSaved([admin, approver])).toBe('Saved.')
    expect(backupSaved(undefined)).toBe('Saved.')
  })

  it('tells everyone else what is set, with nothing to press', () => {
    const html = draw(forCarol)
    expect(text(html)).toBe(`When nobody answers ${SENTENCE}`)
    expect(html).not.toContain('<input')
  })

  it('names nobody when there is no backup', () => {
    expect(nobodyWords({ remind_after: '1_day', approvers: [{ id: 'bob', display: 'Bob', backup: false }] })).toMatch(
      /^After 1 working day with no answer, the platform reminds the Approvers\. /,
    )
  })
})
