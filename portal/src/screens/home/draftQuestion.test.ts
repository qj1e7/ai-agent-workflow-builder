import { describe, expect, it } from 'vitest'
import { asksAboutTheDraft } from './draftQuestion'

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
