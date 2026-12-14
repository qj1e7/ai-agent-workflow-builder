import type { LiveCheckResult, LiveCheckView } from '../api/types'
import { andList } from './run/words'

/** The sketch's first words of a workflow's page line when the live check stopped its last run (ADR 0067). */
export const LAST_RUN_STOPPED = 'Last run stopped before anything ran.'

/** The sketch's lead for a run the live check stopped because a write no longer fits. A key refused or no answer says its own words. */
export const STOPPED_BEFORE = 'Stopped before anything ran.'

/**
 * Whether this person may open the workflow's copy in n8n (ADR 0066, 13 Dec amendment): they have n8n access, they are an Operator, and the
 * platform offers the copy to change. The one rule for the words and the button, on Home, on the workflow's page and on the run page.
 */
export const mayOpenInN8n = ({ n8nAccess, operator, canChange }: { readonly n8nAccess: boolean; readonly operator: boolean; readonly canChange: boolean }): boolean => n8nAccess && operator && canChange

/**
 * Who can fix a write that no longer fits (ADR 0067, point 8, as ADR 0066's 13 Dec amendment changed it). Our block's fields are set in
 * code, so a Jira admin or the platform team fixes it. n8n's block is fixed in the workflow's copy in n8n, so a person the platform lets
 * open it gets Open in n8n and no line, and anyone else is told who can help.
 */
export function liveCheckWho(check: Pick<LiveCheckView, 'fix_by' | 'fields'>, mayOpenN8n: boolean): string | null {
  switch (check.fix_by) {
    case 'jira_admin':
      return check.fields.length > 0 ? `A Jira admin can give ${andList(check.fields)} a default or take it off the create screen.` : 'A Jira admin can fix it.'
    case 'platform_team':
      return 'The platform team can fix it.'
    case 'n8n_copy':
      return mayOpenN8n ? null : 'Someone with n8n access can change the step.'
  }
}

/** What no longer fits and who can fix it, as one sentence for the workflow's page, its Needs you row and a person's chat. */
export const liveCheckLine = (check: Pick<LiveCheckView, 'words' | 'fix_by' | 'fields'>, mayOpenN8n: boolean): string => [check.words, liveCheckWho(check, mayOpenN8n)].filter(Boolean).join(' ')

/** Whether Open in n8n is the button for this check: n8n's own block, where this person may open the copy. */
export const opensInN8n = (check: Pick<LiveCheckView, 'fix_by'>, mayOpenN8n: boolean): boolean => check.fix_by === 'n8n_copy' && mayOpenN8n

/** The workflow's page line: the stop first when the check stopped a run, then what no longer fits and who can fix it. */
export const livePageLine = (check: Pick<LiveCheckView, 'words' | 'fix_by' | 'fields' | 'stopped_run_id'>, mayOpenN8n: boolean): string =>
  `${check.stopped_run_id ? `${LAST_RUN_STOPPED} ` : ''}${liveCheckLine(check, mayOpenN8n)}`

/**
 * The lead of a run the live check stopped, chosen by what the check found and never by its words, on the run page, in its history and on
 * Home: a write that no longer fits follows "Stopped before anything ran." and a refused key or no answer (a check that couldn't finish is
 * no answer) says its own words.
 */
export const stopLead = (stop: { readonly result: LiveCheckResult; readonly words: string }): string => (stop.result === 'doesnt_fit' ? `${STOPPED_BEFORE} ${stop.words}` : stop.words)

/** The button of a run the live check stopped: the check asks again before anything runs (ADR 0067). */
export const START_AGAIN = 'Start again'
