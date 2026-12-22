import { describe, expect, it } from 'vitest'
import { asksAboutTheDraft } from './draftQuestion'
import { asksAboutRecentDraft, clockQuestion, movesTime, replacementOfDraft } from './recentDraft'

describe('a question about the draft open for a change, told from a change by code (C04)', () => {
  it.each([
    'Who would approve this?',
    'Thanks, that helps!',
    'yes',
    'Okay, sounds good.',
    'No, not yet.',
    'What if we moved it to 10 am instead?',
    'Why?',
    'Can we skip approval?',
    'Can I approve it myself?',
    'Show me what would happen. Don’t run it.',
    'Does it run already? Thanks.',
    'Looks good to me',
    'Go ahead',
    'Approve it',
    'Hi there!',
    'Does that create a ticket now?',
    'What time does it run?',
    'Will it post in Teams?',
    'ok, which project does it use?',
    'Can it read closed tickets?',
    'Tell me who approves it.',
    'Could you tell me what it changes?',
    'Is it still waiting for approval? Who approved it so far?',
  ])('reads “%s” as a question', (text) => {
    expect(asksAboutTheDraft(text)).toBe(true)
  })

  it.each([
    'Make it 10 am instead.',
    'Can you make it 10 am?',
    'Could we post at 9?',
    'What about Fridays?',
    'How about every weekday?',
    'Why not run it on Monday?',
    'Does it run at 9? Make it 10.',
    'Is it possible to add a Teams post?',
    'Should it run at 10 instead?',
    'Add a step that emails me?',
    '10 am?',
    '',
  ])('keeps “%s” a change', (text) => {
    expect(asksAboutTheDraft(text)).toBe(false)
  })
})

describe('the last draft in the chat', () => {
  it.each(['Actually, make it 10 am instead.', 'Sorry, could you move it to 10:00?'])('keeps a polite time correction on the selected draft: %s', words => {
    expect(movesTime(words)).toBe(true)
    expect(replacementOfDraft(words)).toBe(false)
    expect(asksAboutRecentDraft(words)).toBe(false)
  })

  it('keeps the ambiguity check on corrections and avoids mixed messages', () => {
    expect(clockQuestion('Actually, make it 10 instead.')).toMatch(/10 am or 10 pm/)
    expect(movesTime('Sorry, make it 10 am and send it.')).toBe(false)
    expect(movesTime('No, make it 10 am instead.')).toBe(false)
    expect(movesTime('Actually, what if we made it 10 am instead?')).toBe(false)
  })

  it('keeps a question about a failed draft with its card', () => {
    expect(asksAboutRecentDraft('What happened here?')).toBe(true)
    expect(asksAboutRecentDraft('What happened during my last run?')).toBe(false)
  })

  it.each(['Use one new Jira ticket in MOCK instead of a fax. Ask before creating it.', 'Actually, send it to Jira instead.', 'No, make it 10 am instead.', 'Replace the fax with a Jira ticket.', 'Change the destination to MOCK.'])('keeps a replacement out of the new task path: %s', words => {
    expect(replacementOfDraft(words)).toBe(true)
  })

  it.each(['Draft a new weekly report.', 'What if we used Jira instead?', 'Start over.', 'Make it 10 am instead.', 'Summarise open bugs and put them in a new Jira ticket.'])('keeps normal routing for %s', words => {
    expect(replacementOfDraft(words)).toBe(false)
  })
})
