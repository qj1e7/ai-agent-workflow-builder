import type { Need } from './home'

/** Home's filter tabs over Needs you. They only narrow the rows already loaded: the count beside the heading stays the one count. */
export const NEED_TABS = ['All', 'Approvals', 'Issues', 'Follow-ups'] as const
export type NeedTab = (typeof NEED_TABS)[number]

/**
 * The tab a row belongs under. Approvals is what Approvals lists too: a request, a deploy or a change that waits for a yes. Issues is
 * what broke or no longer works. Follow-ups is what someone asked, answered or changed that wants a look.
 */
export function tabOf(need: Need): Exclude<NeedTab, 'All'> {
  switch (need.kind) {
    case 'approval':
    case 'deploy':
    case 'confirmation':
      return 'Approvals'
    case 'question':
    case 'reply':
    case 'unanswered':
    case 'news':
      return 'Follow-ups'
    case 'stopped':
    case 'fix':
    case 'connection':
    case 'address':
    case 'moved':
    case 'live_check':
    case 'declined':
      return 'Issues'
  }
}

export const inTab = (need: Need, tab: NeedTab): boolean => tab === 'All' || tabOf(need) === tab

/** The tint of a row's icon tile: red for what stopped or broke, amber for what waits on the person, blue for news and replies. */
export type MarkTone = 'stop' | 'wait' | 'info'

export function markToneOf(need: Need, lineTone: 'err' | 'wait'): MarkTone {
  if (lineTone === 'err') return 'stop'
  return need.kind === 'reply' || need.kind === 'question' || need.kind === 'news' ? 'info' : 'wait'
}

export const NOTHING_IN_TAB = 'Nothing waiting here.'
