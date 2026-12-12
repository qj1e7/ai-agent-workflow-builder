import { describe, expect, it } from 'vitest'
import type { TeamsPostOut } from '../../api/types'
import { emailsLine, rowLine, savedWords, TELL_SYSTEMS } from './teamsPostWords'
import { renewedWords } from './systems'

const NOW = new Date('2026-12-06T03:00:00Z')
const row = (change: Partial<TeamsPostOut>): TeamsPostOut => ({
  kind: 'approvals',
  state: 'connected',
  from_settings: false,
  flow: 'a1b2',
  channel: 'CODESparks Ops',
  email_to: [],
  connected_by: 'Carol',
  connected_at: '2026-12-06T02:02:00Z',
  renewed_by: null,
  renewed_at: null,
  falls_back: false,
  ...change,
})

describe('Teams posts, in the words of ADR 0063 sections 4 to 7', () => {
  it('says who connected which flow and where it posts, and never an address', () => {
    expect(rowLine(row({}), NOW)).toBe('Connected by Carol, today 10:02. Flow …a1b2, posting in CODESparks Ops.')
    expect(rowLine(row({ kind: 'requests', channel: null }), NOW)).toBe('Connected by Carol, today 10:02. Flow …a1b2.')
    expect(rowLine(row({ renewed_by: 'Alice', renewed_at: '2026-12-06T02:20:00Z' }), NOW)).toBe(
      'Connected by Carol, today 10:02. Flow …a1b2, posting in CODESparks Ops. Renewed by Alice, today 10:20.',
    )
  })

  it('says the deploy’s own address is set in the platform’s settings', () => {
    expect(rowLine(row({ from_settings: true, connected_by: null, connected_at: null }), NOW)).toBe(
      'Set in the platform’s settings. Flow …a1b2, posting in CODESparks Ops.',
    )
  })

  it('says a saved address that can’t be used must be pasted again', () => {
    expect(rowLine(row({ state: 'cant_open', flow: null }), NOW)).toBe('Can’t open the saved address. Paste it again.')
    expect(rowLine(row({ state: 'host_not_listed', flow: null }), NOW)).toBe('The saved address is no longer on your team’s Power Automate environment. Paste it again.')
  })

  it('says where each kind goes with nothing connected', () => {
    const off = { state: 'not_connected', flow: null, connected_by: null, connected_at: null } as const
    expect(rowLine(row({ ...off }), NOW)).toBe('Not connected. Cards go to the practice Teams copy.')
    expect(rowLine(row({ ...off, kind: 'tell' }), NOW)).toBe('Not connected, so Tells go nowhere.')
    expect(rowLine(row({ ...off, kind: 'requests', falls_back: true }), NOW)).toBe('Not connected. Team requests go to the approval requests channel.')
    expect(rowLine(row({ ...off, kind: 'requests' }), NOW)).toBe('Not connected.')
  })

  it('shows Tell posts’ list in full', () => {
    expect(emailsLine(row({ kind: 'tell', email_to: ['ana@example.test', 'ben@example.test'] }))).toBe('Emails ana@example.test, ben@example.test.')
    expect(emailsLine(row({ kind: 'tell' }))).toBe('No one is emailed.')
    expect(emailsLine(row({ kind: 'approvals', email_to: ['ana@example.test'] }))).toBeNull()
  })

  it('adds what a save paused to what it said', () => {
    expect(savedWords('Sent a test post. Check CODESparks Ops.', 0)).toBe('Sent a test post. Check CODESparks Ops.')
    expect(savedWords('Sent a test post. Check CODESparks Ops.', 1)).toBe('Sent a test post. Check CODESparks Ops. 1 workflow paused.')
    expect(savedWords('Sent a test post. Check CODESparks Ops.', 2)).toBe('Sent a test post. Check CODESparks Ops. 2 workflows paused.')
  })

  it('calls a renewal of a Tell’s place the Teams address’s', () => {
    for (const system of TELL_SYSTEMS) expect(renewedWords('Carol', '2026-12-06T02:02:00Z', NOW, system)).toBe('Teams address renewed by Carol, today 10:02.')
    expect(renewedWords('Carol', '2026-12-06T02:02:00Z', NOW, 'Jira')).toBe('Key renewed by Carol, today 10:02.')
  })
})
