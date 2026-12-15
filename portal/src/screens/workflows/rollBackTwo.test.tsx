import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import goesBack from '@contracts/fixtures/builder/change.goes-back.json'
import goingBack from '@contracts/fixtures/builder/change.going-back.json'
import versions from '@contracts/fixtures/builder/versions.needs-two.json'
import useCase from '@contracts/fixtures/builder/use-case.versioned.json'
import type { ChangeView, UseCaseView, VersionView } from '../../api/types'
import { clicksByLabel, pressByLabel } from '../../ui/testing'
import { ChangeBanner } from './Change'
import { backToVersionToast, goingBackToast } from './n8nChange'
import { Versions } from './Versions'

const world = vi.hoisted<{ pressed: string[]; rows: unknown[] }>(() => ({ pressed: [], rows: [] }))

vi.mock('../../ui/Button', async (importOriginal) => (await import('../../ui/testing')).recordingButtons(await importOriginal()))
vi.mock('../../api/changeQueries', () => ({
  useOpenChange: () => ({ isPending: false, mutate: () => undefined }),
  useChangePress: () => ({ isPending: false, variables: undefined, mutateAsync: () => Promise.resolve(null) }),
  useGoBack: () => ({
    isPending: false,
    mutate: (version: number, outcome: { onSuccess: () => void }) => {
      world.pressed.push(`change ${String(version)}`)
      outcome.onSuccess()
    },
  }),
}))
vi.mock('../../api/workflowQueries', () => ({
  useVersions: () => ({ data: world.rows }),
  useRollback: () => ({
    isPending: false,
    mutate: (asked: { version: number }, outcome: { onSuccess: (view: { version: number }) => void }) => {
      world.pressed.push(`at once ${String(asked.version)}`)
      outcome.onSuccess({ version: 3 })
    },
  }),
}))
vi.mock('../../api/context', () => ({ useErrorWords: () => () => 'Something went wrong.' }))
vi.mock('../../api/queries', async (importOriginal) => ({ ...(await importOriginal<object>()), useMe: () => ({ data: undefined }) }))
vi.mock('../drafted/ChecksBeforeDeploy', () => ({ CheckLines: () => null }))

const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
const ROWS = versions.versions as unknown as VersionView[]
const NEEDS = 'It needs two Approvers, because “Delete the old ticket” deletes something.'

function press(rows: VersionView[]): string[] {
  world.rows = rows
  const said: string[] = []
  renderToStaticMarkup(<Versions useCase={useCase as unknown as UseCaseView} now={new Date('2026-12-15T01:00:00Z')} nameOf={(id) => id} operator say={(words) => said.push(words)} />)
  const label = [...clicksByLabel.keys()].find((key) => key.startsWith('Roll back'))
  pressByLabel(label ?? 'Roll back')
  return said
}

describe('Roll back to a version that needs two Approvers (ADR 0070)', () => {
  beforeEach(() => {
    clicksByLabel.clear()
    world.pressed.length = 0
  })

  it('opens a change and says nothing is live yet', () => {
    expect(press(ROWS)).toEqual([goingBackToast(1)])
    expect(world.pressed).toEqual(['change 1'])
  })

  it('puts any other version back at once, as before', () => {
    expect(press(ROWS.map((row) => ({ ...row, needs: null })))).toEqual([backToVersionToast(1, 3)])
    expect(world.pressed).toEqual(['at once 1'])
  })

  const banner = (change: unknown) => {
    const it = change as ChangeView
    return text(renderToStaticMarkup(<ChangeBanner useCaseId={it.use_case_id} offer={{ use_case_id: it.use_case_id, sandbox: 'unavailable', can_change: false, why_not: null, change: it }} primary say={() => undefined} />))
  }

  it('shows the change while it is checked, then with what it goes back to, how many it needs and Deploy to live', () => {
    expect(banner(goingBack)).toContain('Going back to version 1.')
    const ready = banner(goesBack)
    expect(ready).toContain('Goes back to version 1, as it was.')
    expect(ready).toContain(NEEDS)
    expect(ready).toContain('Deploy to live')
  })
})
