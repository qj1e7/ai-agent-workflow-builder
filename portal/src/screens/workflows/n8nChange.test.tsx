import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it } from 'vitest'
import agentUseCase from '../../../../contracts/fixtures/cards/use-case.json'
import { ApiProvider } from '../../api/context'
import { createDevSession } from '../../api/session'
import type { N8nBlockView, UseCaseView, VersionView } from '../../api/types'
import { StatusBanner } from './Banner'
import { backToVersionToast, madeWords, needsFix } from './n8nChange'
import { StatusPills } from './Status'
import needsTwo from '@contracts/fixtures/builder/versions.needs-two.json'
import { Versions } from './Versions'
import { setTeamZone } from './times'
import { bannerOf, versionLine, type Viewer } from './workflow'

const ALICE: Viewer = { id: 'alice', operator: true, approver: true }
const BOB: Viewer = { id: 'bob', operator: false, approver: true }
const NOW = new Date('2026-11-09T11:00:00+08:00')
const nameOf = (id: string) => ({ alice: 'Alice Tan', carol: 'Carol' })[id] ?? id
const block = (kind: N8nBlockView['kind'], name: string) => ({ kind, name }) as N8nBlockView
const BASE = agentUseCase as UseCaseView
const on = { ...BASE, state: 'on', version: 4, last_run: null } as UseCaseView
const facts = (useCase: UseCaseView, viewer: Viewer = ALICE) => ({ useCase, viewer, now: NOW, nameOf })
const text = (html: string) => html.replace(/<[^>]*>/g, ' ').replaceAll('&#x27;', "'").replace(/\s+/g, ' ').trim()

describe('the workflow page’s banner for a graded version', () => {
  it('offers no way to add the step back: a version with a write and no approval step can run, so the banner leaves it to the usual one', () => {
    const noStep = { ...on, grade: 'can_run', blocks: [block('read', 'Check releases'), block('write', 'Create ticket')] } as UseCaseView
    expect(bannerOf(facts(noStep)).tone).toBe('ok')
    expect(bannerOf(facts(noStep)).action).toBeNull()
  })

  it('says what a version that needs a fix must have fixed, in the safety checker’s words, and offers Undo to the version before', () => {
    const fix = { ...on, grade: 'cant_run', findings: ['“Send email” is not a block we run.', 'Another.'] } as UseCaseView
    expect(bannerOf(facts(fix))).toEqual({ tone: 'bad', text: 'Needs a fix: “Send email” is not a block we run. Another.', action: { kind: 'undo', to: 3, inUse: 4 } })
  })

  it('says the findings and who can clear them, with nothing to press, when the page has no fix of its own to offer', () => {
    const fix = { ...on, grade: 'cant_run', findings: ['“Send email” is not a block we run.'] } as UseCaseView
    const said = { tone: 'bad', text: 'Needs a fix: “Send email” is not a block we run. An Operator can change it through a sandbox copy.', action: null }
    expect(bannerOf(facts({ ...fix, version: 1 })), 'there is no version before the first').toEqual(said)
    expect(bannerOf(facts(fix, BOB)), 'an Approver reads the findings too').toEqual(said)
    expect(bannerOf(facts({ ...fix, version: 1, findings: [] })).text, 'with no finding on record').toBe('Needs a fix: it can’t run as the platform expects. An Operator can change it through a sandbox copy.')
  })

  it('draws the findings alone, with no link or button', () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <StatusBanner banner={{ tone: 'bad', text: 'Needs a fix: “Send email” is not a block we run.', action: null }} resuming={false} onResume={() => undefined} />
      </MemoryRouter>,
    )
    expect(html).not.toMatch(/<(?:a|button)\b/)
    expect(text(html)).toBe('Needs a fix: “Send email” is not a block we run.')
  })

  describe('after the team time zone changed', () => {
    afterEach(() => setTeamZone(undefined))
    const findings = ['It does not run on London time. Save its schedule again, or change its time zone in n8n.']
    const singapore = { day: 'monday', at: '09:00', time_zone: 'Asia/Singapore', owner_name: 'Alice', held: null } as const
    const offZone = { ...on, grade: 'cant_run', findings, schedule: singapore } as UseCaseView

    it('offers to save the schedule again, which lays it out on the team’s zone, never Undo to a version on the old one', () => {
      setTeamZone('Europe/London')
      const owner = 'Saving makes you the owner of this schedule. Its runs then count as your work, so you won’t be able to approve them.'
      expect(bannerOf(facts(offZone))).toEqual({ tone: 'bad', text: `Needs a fix: ${findings.join(' ')} ${owner}`, action: { kind: 'resave', day: 'monday', at: '09:00' } })
      expect(bannerOf(facts(offZone, BOB)).action).toBeNull()
      expect(bannerOf(facts({ ...offZone, schedule: { ...singapore, time_zone: 'Europe/London' } })).action, 'on the team’s zone, the fix is elsewhere').toEqual({ kind: 'undo', to: 3, inUse: 4 })
    })

    it('never offers Save the schedule again on a workflow made in n8n, whose schedule the platform won’t save, and falls back to Undo or the findings alone', () => {
      setTeamZone('Europe/London')
      const made = { ...offZone, made_in_n8n_by: 'per_dana' } as UseCaseView
      expect(bannerOf(facts(made))).toEqual({ tone: 'bad', text: `Needs a fix: ${findings.join(' ')}`, action: { kind: 'undo', to: 3, inUse: 4 } })
      expect(bannerOf(facts({ ...made, version: 1 })).action).toBeNull()
    })

    it('draws Save the schedule again as the main button', () => {
      const html = renderToStaticMarkup(<StatusBanner banner={{ tone: 'bad', text: 'x', action: { kind: 'resave', day: 'monday', at: '09:00' } }} resuming={false} onResume={() => undefined} />)
      expect(html).toMatch(/_primary_[^>]*>Save the schedule again/)
    })
  })

  it('says a workflow deleted in n8n will not run again, with no action, and says it before anything else', () => {
    const gone = { ...on, grade: 'cant_run', deleted_in_n8n_at: '2026-11-09T01:00:00Z' } as UseCaseView
    expect(bannerOf(facts(gone))).toEqual({ tone: 'off', text: 'Deleted in n8n. It won’t run again. Its runs and versions are kept.', action: null })
  })

  it('leaves a safe version to the usual banner', () => {
    expect(bannerOf(facts({ ...on, grade: 'can_run' })).tone).toBe('ok')
  })

  it('draws Undo as the quiet button', () => {
    const html = renderToStaticMarkup(<StatusBanner banner={{ tone: 'bad', text: 'x', action: { kind: 'undo', to: 3, inUse: 4 } }} resuming={false} onResume={() => undefined} />)
    expect(text(html)).toContain('Undo')
    expect(html).not.toMatch(/_primary_/)
  })

  it('says the same words as the chat card for each grade', () => {
    expect(needsFix({ grade: 'can_run' })).toBe(false)
    expect(needsFix({ grade: null })).toBe(false)
    expect(needsFix({})).toBe(false)
    expect(needsFix({ grade: 'cant_run' })).toBe(true)
    expect(needsFix({ grade: 'cant_run' })).toBe(true)
  })
})

describe('the state pill', () => {
  const pill = (state: UseCaseView['state']) => text(renderToStaticMarkup(<StatusPills useCase={{ state }} />))
  it('reads Live or Paused, and Needs you is no state word', () => {
    expect(pill('on')).toBe('Live')
    expect(pill('paused')).toBe('Paused')
  })
  it('reads Paused for a workflow the platform turned off', () => {
    expect(pill('changed_outside')).toBe('Paused')
  })
})

describe('the Versions words', () => {
  const version = (change: Partial<VersionView>): VersionView => ({ version: 4, at: '2026-11-09T01:00:00Z', by: 'alice', via: null, change: null, undid: null, running: false, publisher_unknown: false, ...change })

  it('says a version published in n8n with what it changed and who made it', () => {
    const made = version({ made: 'published_in_n8n', changes: ['Now runs every day at 7:30.', 'Deleted “Ask for a yes”.'] })
    expect(versionLine(made, NOW, nameOf)).toBe('Today, 9:00. Changed in n8n. Now runs every day at 7:30. Deleted “Ask for a yes”. Alice Tan.')
  })

  it('says someone we don’t know when the People list could not match the publisher', () => {
    const made = version({ made: 'published_in_n8n', by: null, publisher_unknown: true, changes: ['Now runs every day at 7:30.'] })
    expect(versionLine(made, NOW, nameOf)).toBe('Today, 9:00. Changed in n8n. Now runs every day at 7:30. Someone we don’t know.')
  })

  it('says a roll back and a yes put back in the sketch’s words', () => {
    expect(madeWords({ made: 'rolled_back', rolled_back_to: 2 })).toBe('Rolled back to version 2')
    expect(madeWords({ made: 'yes_put_back' })).toBe('Put “Ask an Approver” back')
    expect(madeWords({ made: 'moved_to_n8n' })).toBe('Moved to its own n8n workflow')
    expect(madeWords({ made: 'repository_renamed', changes: [] })).toBe('Reads the new name of a repository that moved on GitHub.')
    expect(versionLine(version({ made: 'rolled_back', rolled_back_to: 2 }), NOW, nameOf)).toBe('Today, 9:00. Rolled back to version 2. Alice Tan.')
    expect(madeWords({ made: null })).toBeNull()
  })

  it('says what a change through a sandbox copy changed, in its approval’s words, never a guess at what it changed', () => {
    const changed = version({ made: 'changed', changes: ['Now runs every Monday at 11:00.'] })
    expect(versionLine(changed, NOW, nameOf)).toBe('Today, 9:00. Changed through a sandbox copy. Now runs every Monday at 11:00. Alice Tan.')
    expect(versionLine(version({ made: 'changed', changes: [] }), NOW, nameOf)).toBe('Today, 9:00. Changed through a sandbox copy. Alice Tan.')
  })

  it('says a version a fix put live is a fix, with what it changed', () => {
    const fixed = version({ made: 'fixed', changes: ['Changed “Read new releases”.'] })
    expect(versionLine(fixed, NOW, nameOf)).toBe('Today, 9:00. Fixed after a stopped run. Changed “Read new releases”. Alice Tan.')
  })

  it('names nobody for settings saved in n8n, because n8n names nobody', () => {
    const saved = version({ made: 'settings_changed_in_n8n', by: null, changes: ['Changed its settings: the error workflow.'] })
    expect(versionLine(saved, NOW, nameOf)).toBe('Today, 9:00. Changed its settings: the error workflow. Saved in n8n, with nothing published.')
  })

  it('says what a roll back did, as the sketch’s message', () => {
    expect(backToVersionToast(2, 5)).toBe('Back to version 2, saved as version 5.')
  })
})

describe('Roll back in the versions list', () => {
  const versions: VersionView[] = [
    { version: 4, at: '2026-11-09T01:00:00Z', by: 'alice', via: null, change: null, undid: null, running: true, publisher_unknown: false, made: 'published_in_n8n', grade: 'cant_run', changes: ['Deleted “Ask for a yes”.'] },
    { version: 3, at: '2026-11-08T01:00:00Z', by: 'alice', via: 'page', change: null, undid: null, running: false, publisher_unknown: false, grade: 'can_run' },
    { version: 2, at: '2026-11-07T01:00:00Z', by: 'alice', via: 'page', change: null, undid: null, running: false, publisher_unknown: false },
  ]
  const draw = (operator: boolean, rows: VersionView[] = versions) => {
    const session = createDevSession(null)
    const useCase = { ...on, version: 4 }
    const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
    queryClient.setQueryData(['versions', session.cacheScope(), useCase.use_case_id, 4], rows)
    return renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Versions useCase={useCase} now={NOW} nameOf={nameOf} operator={operator} say={() => undefined} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
  }
  const rollBacks = (html: string) => [...html.matchAll(/<button\b[^>]*>Roll back<span[^>]*> to version (\d)/g)].map((m) => m[1])

  it('puts Roll back on each n8n version but the one in use', () => {
    expect(rollBacks(draw(true))).toEqual(['3'])
  })

  it('shows an Approver no Roll back', () => {
    expect(rollBacks(draw(false))).toEqual([])
  })

  it('shows none on a workflow that runs on the shared n8n workflow', () => {
    expect(rollBacks(draw(true, versions.map((row) => ({ ...row, grade: null }))))).toEqual([])
  })

  it('says before the press that a version needs two Approvers, to an Operator only (ADR 0070)', () => {
    const two = needsTwo.versions.map((row) => ({ ...row, version: row.version + 1 })) as VersionView[]
    const said = 'It needs two Approvers, because “Delete the old ticket” deletes something.'
    const html = draw(true, two)
    expect(rollBacks(html)).toEqual(['2'])
    expect(text(html).split(said)).toHaveLength(2)
    expect(text(draw(false, two))).not.toContain(said)
    expect(text(draw(true))).not.toContain('It needs')
  })

  it('says what made each version', () => {
    expect(text(draw(true))).toContain('Changed in n8n. Deleted “Ask for a yes”. Alice Tan.')
  })
})

describe('a draft’s versions (I1, walk 12 Dec 2026)', () => {
  const draft = { ...BASE, state: 'draft', version: 2, last_run: null } as UseCaseView
  const versions: VersionView[] = [
    { version: 2, at: '2026-11-09T01:00:00Z', by: 'carol', via: 'page', change: null, undid: null, running: false, publisher_unknown: false, made: 'changed', grade: 'can_run', changes: ['Now runs every day at 9:00.'] },
    { version: 1, at: '2026-11-08T01:00:00Z', by: null, via: null, change: null, undid: null, running: false, publisher_unknown: false, grade: 'can_run' },
  ]
  const html = (() => {
    const session = createDevSession(null)
    const queryClient = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
    queryClient.setQueryData(['versions', session.cacheScope(), draft.use_case_id, 2], versions)
    return renderToStaticMarkup(
      <QueryClientProvider client={queryClient}>
        <ApiProvider session={session} platformFetch={fetch} origin="http://portal.test">
          <MemoryRouter>
            <Versions useCase={draft} now={NOW} nameOf={nameOf} operator say={() => undefined} />
          </MemoryRouter>
        </ApiProvider>
      </QueryClientProvider>,
    )
  })()

  it('lists the edit kept in the sandbox as a version, with who made it, when and what changed, as a live workflow’s list does', () => {
    expect(text(html)).toContain('Version 2 Today, 9:00. Changed through a sandbox copy. Now runs every day at 9:00. Carol.')
  })

  it('says version 1 is the one it was set up with, since a draft was never turned on', () => {
    expect(text(html)).toContain('Version 1 The version it was set up with.')
    expect(text(html)).not.toContain('turned on')
  })

  it('has no version in use and no Roll back, since a draft runs nothing and the platform refuses a roll back of one', () => {
    expect(text(html)).not.toContain('in use')
    expect(html).not.toContain('Roll back')
  })
})
