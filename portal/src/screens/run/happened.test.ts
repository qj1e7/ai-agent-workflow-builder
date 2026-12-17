import { describe, expect, it } from 'vitest'
import type { ApprovalActionView, ApprovalStepView } from '../../api/types'
import { foundLine, holdsARequest, noticeLine, previewOf, runByWords, statusOf, whyNotYou } from './happened'
import { factsOf } from './words'

const NOW = new Date('2026-11-25T10:00:00+08:00')
const NOBODY = { ownsIt: false, startedIt: false, retriedIt: false, schedule: false } as const
const STARTER = { ...NOBODY, ownsIt: true, startedIt: true }
const named = (id: string) => ({ alice: 'Alice', bob: 'Bob', carol: 'Carol' })[id] ?? id

const ticket = (fields: Record<string, unknown>, project = 'MOCK'): ApprovalActionView => ({
  connector: 'jira',
  operation: 'create_ticket',
  target: { project },
  fields,
  site_name: 'the practice Jira',
})

describe('the line of what was found', () => {
  const release = { version: '0.165.0', at: '2026-11-18T08:00:00Z' }

  it('names the software, its newest release and the day it came out, from the run’s own facts', () => {
    expect(foundLine(release, 'FastAPI release check', 'cards', NOW)).toBe('FastAPI 0.165.0 is out (18 Nov).')
  })

  it('leaves the day out when the run did not read one, and never guesses it', () => {
    expect(foundLine({ version: '0.165.0', at: null }, 'FastAPI release check', 'cards', NOW)).toBe('FastAPI 0.165.0 is out.')
  })

  it('adds the year when the release is from another year', () => {
    expect(foundLine({ version: '0.1.0', at: '2025-12-30T08:00:00Z' }, 'FastAPI release check', 'cards', NOW)).toBe('FastAPI 0.1.0 is out (30 Dec 2025).')
  })

  it('says Version when the workflow’s name does not say what software it checks', () => {
    expect(foundLine(release, 'Morning check', 'cards', NOW)).toBe('Version 0.165.0 is out (18 Nov).')
  })

  it('says nothing when no release was read, or when the workflow watches many pieces of software', () => {
    expect(foundLine(null, 'FastAPI release check', 'cards', NOW)).toBeNull()
    expect(foundLine(release, 'Software watchlist', 'software_watchlist', NOW)).toBeNull()
  })
})

describe('the ticket as a small preview', () => {
  it('gives the title, then the first line of the text as a one-line gist', () => {
    const preview = previewOf(ticket({ title: 'New FastAPI release 0.165.0', body: 'Links the release notes. Suggests reviewing whether to upgrade.\nMore lines.\nhttps://example.com' }))
    expect(preview).toEqual({ title: 'New FastAPI release 0.165.0', gist: 'Links the release notes. Suggests reviewing whether to upgrade.' })
  })

  it('cuts a long first line at a word, with an ellipsis', () => {
    const body = `${'word '.repeat(40)}end`
    const { gist } = previewOf(ticket({ title: 'T', body }))
    expect(gist?.length).toBeLessThanOrEqual(100)
    expect(gist?.endsWith('…')).toBe(true)
    expect(gist).not.toMatch(/\s…$/)
  })

  it('has no gist when there is no text, and still names the write', () => {
    expect(previewOf(ticket({ title: 'Only a title' }))).toEqual({ title: 'Only a title', gist: null })
    expect(previewOf(ticket({})).title).toBe('Create 1 Jira ticket')
  })
})

describe('the notice in Teams', () => {
  const step = (over: Partial<ApprovalStepView> = {}): ApprovalStepView => ({ index: 0, label: 'Team approver', status: 'open', decided_by: null, decided_at: null, reason: null, post: 'sent', sent_to: [], sent_at: '2026-11-25T02:25:00Z', ...over })

  it('says when it went, with the day when that was another day', () => {
    expect(noticeLine([step()], NOW)).toBe('Notice in Teams 10:25.')
    expect(noticeLine([step({ sent_at: '2026-11-24T02:25:00Z' })], NOW)).toBe('Notice in Teams Tue 24 Nov, 10:25.')
  })

  it('says so when Teams could not be reached, and nothing before it is tried', () => {
    expect(noticeLine([step({ post: 'failed', sent_at: null })], NOW)).toBe('Teams could not be reached, so no notice went there.')
    expect(noticeLine([step({ post: 'waiting', sent_at: null })], NOW)).toBeNull()
  })
})

describe('the status on the right of the top line', () => {
  const facts = (state: Parameters<typeof factsOf>[0], known: Parameters<typeof factsOf>[1] = {}) => factsOf(state, { count: 1, ...known })

  it.each([
    [facts('awaiting_approval'), 'Waiting for approval', 'wait'],
    [facts('acting', { approvedBy: ['bob'] }), 'Approved by Bob', 'new'],
    [facts('succeeded', { approvedBy: ['bob'], refs: ['MOCK-1'] }), 'Done', 'ok'],
    [facts('rejected', { declinedBy: 'bob' }), 'Declined', 'quiet'],
    [facts('failed'), 'Stopped', 'bad'],
    [facts('working'), 'Running', 'new'],
  ] as const)('says %o as %s', (given, label, tone) => {
    expect(statusOf(given, named)).toEqual({ label, tone })
  })

  it('names both Approvers once two have approved', () => {
    expect(statusOf(facts('acting', { approvedBy: ['carol', 'bob'] }), named).label).toBe('Approved by Carol and Bob')
  })

  it('says Running while a run writes before anyone is named', () => {
    expect(statusOf(facts('acting'), named).label).toBe('Running')
  })
})

describe('who ran it', () => {
  it('names the person, or says it ran on its schedule', () => {
    expect(runByWords('person', 'carol', named)).toBe('run by Carol')
    expect(runByWords('schedule', null, named)).toBe('run on its schedule')
    expect(runByWords('person', null, named)).toBe('run')
    expect(runByWords('person', 'carol', named, true), 'a test run says so, as the sketch labels it').toBe('check run by Carol')
  })
})

describe('why this reader can’t decide', () => {
  it('tells the person who started the run that it is their own', () => {
    expect(whyNotYou('own_work', STARTER)).toBe('You can’t approve your own run.')
  })

  it('gives the owner who did not start it, and someone who retried it, their own reason', () => {
    expect(whyNotYou('own_work', { ...NOBODY, ownsIt: true })).toContain('You set this workflow up, so another Approver must decide.')
    expect(whyNotYou('own_work', { ...NOBODY, retriedIt: true })).toContain('You retried this run, so another Approver must decide.')
  })

  it('tells anyone else who can, and an Approver nothing', () => {
    expect(whyNotYou('not_an_approver', null)).toBe('Only an Approver can decide.')
    expect(whyNotYou(null, null)).toBeNull()
  })
})

describe('whether a run holds a request', () => {
  it.each(['awaiting_approval', 'acting', 'succeeded', 'rejected', 'expired', 'lost'] as const)('%s does', (state) => {
    expect(holdsARequest(state)).toBe(true)
  })

  it.each(['working', 'failed'] as const)('%s doesn’t', (state) => {
    expect(holdsARequest(state)).toBe(false)
  })
})
