import { describe, expect, it } from 'vitest'
import { asksAboutTheDraft, draftIntent } from './draftQuestion'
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
    'Will it send a notification instead?',
    'Can I change the project later?',
    'What if I asked you to add a Teams post?',
    'Is there a way to preview the steps?',
    'If it ran every day, would I get a message?',
    'What about approvals?',
    'Can you give me a summary instead?',
    'Can you run a preview?',
    'Could you send me a quick recap?',
    'Can we change it later?',
    'Would it be possible to run a test?',
    'Could we edit this after approval?',
    'Please make the explanation shorter.',
    'Can you run it now?',
    'Would you create a ticket now?',
    'Do not change anything. Move to Friday?',
    'Could you move it to Friday? Please don’t change anything yet.',
    'Make it 10 am? No changes please.',
    'Change it to 10 am, but do not change the draft yet.',
    'How will I know if it worked',
    'Could I move it if I needed to?',
    'Every time it runs, who approves?',
    'Friday, will I need approval?',
    'Will you notify me when this runs?',
    'Can you summarize this draft?',
    'Can you check where it posts?',
    'What if I\nmove it to Tuesday?',
    'What if I changed the time? Keep everything else.',
    'Will we need approval? Keep the schedule.',
    'What will change? Please keep your answer brief.',
    'Check who approves this',
    'Summarise the draft',
    'No change is needed.',
    'No changes needed. Keep what’s there.',
    'Should it run without approval instead?',
    'What data would you use instead?',
    'Can we skip approval? Create a ticket.',
    'Could you please skip approval?',
    'Could you just skip approval?',
    'Please only skip approval?',
    'Would you please approve it?',
  ])('reads “%s” as a question', (text) => {
    expect(asksAboutTheDraft(text)).toBe(true)
  })

  it.each(['', 'No-change requested.', 'No-email reminders.'])('never interprets “%s” as a command', (text) => {
    expect(draftIntent(text)).not.toBe('change')
  })

  it.each([
    'Make it 10 am instead.',
    'Change it to Tuesday. Don’t change anything else.',
    'Move it to Friday, no changes to the time.',
    'Can you make it 10 am?',
    'Could you please change the name to Friday report?',
    'Please update the schedule to weekdays.',
    'Actually, send it to Teams instead.',
    'Could we post at 9?',
    'What about Fridays?',
    'What about Tuesdays?',
    'How about every Tuesday at 10 am?',
    'Could you email the result instead?',
    'How about every weekday?',
    'Keep only open bugs.',
    'No, change the project to MOCK.',
    'Please keep just the release check.',
    'Why not run it on Monday?',
    'Does it run at 9? Make it 10.',
    'Is it possible to add a Teams post?',
    'Should it run at 10 instead?',
    'Add a step that emails me?',
    '10 am?',
  ])('keeps “%s” a change', (text) => {
    expect(draftIntent(text)).toBe('change')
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
    expect(asksAboutRecentDraft('Why did we go from Jira to GitHub?')).toBe(true)
    expect(asksAboutRecentDraft('Why did we switch systems?')).toBe(true)
    expect(asksAboutRecentDraft('What is the difference between Jira and GitHub?')).toBe(false)
    expect(asksAboutRecentDraft('What happened during my last run?')).toBe(false)
  })

  it.each(['Use one new Jira ticket in MOCK instead of a fax. Ask before creating it.', 'Actually, send it to Jira instead.', 'No, make it 10 am instead.', 'Replace the fax with a Jira ticket.', 'Change the destination to MOCK.'])('keeps a replacement out of the new task path: %s', words => {
    expect(replacementOfDraft(words)).toBe(true)
  })

  it.each(['Draft a new weekly report.', 'What if we used Jira instead?', 'Start over.', 'Make it 10 am instead.', 'Summarise open bugs and put them in a new Jira ticket.'])('keeps normal routing for %s', words => {
    expect(replacementOfDraft(words)).toBe(false)
  })
})
