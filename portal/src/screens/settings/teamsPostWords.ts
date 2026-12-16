import type { PostsKind, TeamsPostOut } from '../../api/types'
import { sketchWhen, TELL_SYSTEMS } from './systems'

export { TELL_SYSTEMS }

/** The card's rows, in the order the sketch draws them (ADR 0063, section 1). */
export const TEAMS_POSTS: readonly (readonly [PostsKind, string])[] = [
  ['approvals', 'Approval requests'],
  ['tell', 'Tell posts'],
  ['requests', 'Team requests'],
]

export const TEAMS_POSTS_TITLE = 'Teams posts'
export const TEAMS_POSTS_LEAD = 'The platform’s own cards in Teams. Stopped runs go to the approval requests channel. A workflow’s own Teams steps use their own Microsoft Teams key, set in Systems.'
export const TEAMS_POSTS_OPERATORS = 'Any Admin can connect these. Each save sends a test post first. Nobody sees an address after it is saved.'
export const TEAMS_POSTS_READ_ONLY = 'Admins connect these.'
export const PASTE_IT = 'Paste the address from your flow’s first step.'
export const REQUESTS_EMPTY = 'Leave empty to use the approval requests channel.'
export const KEEP_SAVED = 'Leave empty to keep the saved one'
export const NO_HOSTS = 'Ask whoever runs the platform to name your Power Automate environment first.'
export const CANT_KEEP = 'Teams posts can’t be saved yet. Ask whoever runs the platform to set its settings key.'
export const TEST_AND_SAVE = 'Test and save'

/** What Disconnect leaves, said before it asks. It pauses nothing (ADR 0063, section 5). */
export const DISCONNECT_THEN: Record<PostsKind, string> = {
  approvals: 'Cards then go to the practice Teams copy.',
  tell: 'Tells then post nothing.',
  requests: 'Team requests then go to the approval requests channel.',
}

const NOT_CONNECTED: Record<PostsKind, string> = {
  approvals: 'Not connected. Cards go to the practice Teams copy.',
  tell: 'Not connected, so Tells go nowhere.',
  requests: 'Not connected.',
}

/**
 * One row's state, never an address, not even to the person who saved it. A flow's last 4 characters tell flows apart (ADR 0063, section 4).
 * A channel's name is a label for people, and team requests have none.
 */
export function rowLine(row: TeamsPostOut, now: Date): string {
  switch (row.state) {
    case 'cant_open':
      return 'Can’t open the saved address. Paste it again.'
    case 'host_not_listed':
      return 'The saved address is no longer on your team’s Power Automate environment. Paste it again.'
    case 'not_connected':
      return row.kind === 'requests' && row.falls_back ? 'Not connected. Team requests go to the approval requests channel.' : NOT_CONNECTED[row.kind]
    case 'connected': {
      const flow = row.flow ? ` Flow …${row.flow}${row.channel && row.kind !== 'requests' ? `, posting in ${row.channel}` : ''}.` : ''
      const who = row.from_settings || !row.connected_by || !row.connected_at ? 'Set in the platform’s settings.' : `Connected by ${row.connected_by}, ${sketchWhen(row.connected_at, now)}.`
      const renewed = row.renewed_by && row.renewed_at ? ` Renewed by ${row.renewed_by}, ${sketchWhen(row.renewed_at, now)}.` : ''
      return `${who}${flow}${renewed}`
    }
  }
}

/** Tell posts' list, in full: anyone signed in may see it (ADR 0063, section 4). */
export function emailsLine(row: TeamsPostOut): string | null {
  if (row.kind !== 'tell') return null
  return row.email_to.length ? `Emails ${row.email_to.join(', ')}.` : 'No one is emailed.'
}

/** What a save said, and how many live workflows it paused. Only a different flow for Tell posts pauses any. */
export function savedWords(said: string, paused: number): string {
  if (paused === 0) return said
  return `${said} ${paused === 1 ? '1 workflow paused.' : `${paused} workflows paused.`}`
}

/** A row that needs its address pasted again. */
export const needsPaste = (row: TeamsPostOut): boolean => row.state === 'cant_open' || row.state === 'host_not_listed'
