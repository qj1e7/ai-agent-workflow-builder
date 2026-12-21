import { describe, expect, it } from 'vitest'
import type { TeamsPostOut } from '../../api/types'
import { deliveryWords, failureText, NOTE_LIMIT, NOTE_ROOM, reportNote, TEAM_READS, teamRequestDestination } from './support'

describe('the failure text', () => {
  it('drops the error type and keeps every sentence the platform wrote', () => {
    expect(failureText('ModelNeeded: Connect an AI model in Settings.')).toBe('Connect an AI model in Settings.')
    expect(failureText('The workflow called write_action out of order. Reload it from git, then start a new run')).toBe(
      'The workflow called write_action out of order. Reload it from git, then start a new run.',
    )
  })

  it('is empty when nothing is left', () => {
    expect(failureText('')).toBe('')
  })
})

describe('the note on a report', () => {
  it('is what the troubleshooter found, then the person’s words', () => {
    expect(reportNote('It broke.', '  Please look.  ', 'Alice')).toBe('It broke.\n\nNote from Alice: Please look.')
    expect(reportNote('It broke.', '', 'Alice')).toBe('It broke.')
  })

  it('never goes over what the platform keeps, and trims the troubleshooter before the person', () => {
    const note = reportNote('x'.repeat(5000), 'y'.repeat(5000), 'Alice')
    expect(note.length).toBeLessThanOrEqual(NOTE_LIMIT)
    expect(note.endsWith('y'.repeat(NOTE_ROOM))).toBe(true)
  })

  it('keeps the person’s words whole when the display name is very long', () => {
    const own = 'Please look at this before Friday. '.repeat(14).trim().slice(0, NOTE_ROOM)
    const note = reportNote('z'.repeat(5000), own, 'N'.repeat(900))
    expect(note.length).toBeLessThanOrEqual(NOTE_LIMIT)
    expect(note.endsWith(own)).toBe(true)
  })
})

describe('where the card went', () => {
  it('claims Teams only when the platform said it went', () => {
    expect(deliveryWords({ posted_to_teams: true, not_posted_because: null })).toContain('posted in the team’s Teams channel')
    expect(deliveryWords({ posted_to_teams: false, not_posted_because: 'no_channel' })).toContain('No Teams channel is set up')
    expect(deliveryWords({ posted_to_teams: false, not_posted_because: 'failed' })).toContain('Teams did not take it')
    expect(deliveryWords({ posted_to_teams: false, not_posted_because: 'not_confirmed' })).toContain('may or may not be in the team’s Teams channel')
    expect(deliveryWords({ posted_to_teams: false, not_posted_because: 'not_confirmed' })).not.toBe(deliveryWords({ posted_to_teams: false, not_posted_because: 'failed' }))
    expect(deliveryWords({ posted_to_teams: false, not_posted_because: 'posting' })).toContain('still going')
    expect(deliveryWords({ posted_to_teams: false, not_posted_because: 'no_channel' })).not.toMatch(/was (also )?posted/)
  })
})

describe('where a team request goes, said before it is saved', () => {
  it('says who reads it, by role and the list they find it in (C18)', () => {
    expect(TEAM_READS).toBe('Every Operator and Approver sees this under Team requests on Workflows, and decides.')
  })

  const row = (kind: TeamsPostOut['kind'], state: TeamsPostOut['state'], channel: string | null, falls_back = false): TeamsPostOut =>
    ({ kind, state, channel, falls_back, from_settings: true, flow: null, email_to: [], connected_by: null, connected_at: null, renewed_by: null, renewed_at: null })

  it('names the team requests channel when it has its own', () => {
    expect(teamRequestDestination([row('approvals', 'connected', 'Approvals'), row('requests', 'connected', 'Support asks')])).toEqual({
      button: 'Save and notify Teams',
      note: 'Saving also posts a card in Teams, in Support asks. The card links back here and leaves your note out.',
    })
  })

  it('says when the card goes to the approval requests channel instead', () => {
    expect(teamRequestDestination([row('approvals', 'connected', 'Approvals'), row('requests', 'not_connected', null, true)])).toEqual({
      button: 'Save and notify Teams',
      note: 'Saving also posts a card in Teams, in Approvals. Team requests have no channel of their own, so it goes where approval requests go. The card links back here and leaves your note out.',
    })
  })

  it('names the channel plainly when it has no name', () => {
    expect(teamRequestDestination([row('requests', 'connected', null)])?.note).toContain('in the team requests channel.')
  })

  it('keeps Save the request when nothing is posted', () => {
    expect(teamRequestDestination([row('approvals', 'not_connected', null), row('requests', 'not_connected', null)])).toEqual({
      button: 'Save the request',
      note: 'No Teams channel is set up for team requests, so the team will see it only in the app.',
    })
  })

  it('says it may post when where it goes is not known yet', () => {
    expect(teamRequestDestination(undefined)).toEqual({ button: 'Save the request', note: 'It may also post a card in the team’s Teams channel.' })
  })
})
