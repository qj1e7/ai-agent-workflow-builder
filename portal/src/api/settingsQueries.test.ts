import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'
import alices from '../../../contracts/fixtures/settings/team-defaults.alice.json'
import carols from '../../../contracts/fixtures/settings/team-defaults.carol.json'
import type { ApiClient } from './client'
import { setTeamDefaultOptions, settingsKeys } from './settingsQueries'
import { ALICE, AS_CAROL, pressedThenSwitched } from './testing'
import type { TeamDefaultsOut } from './types'

const BEFORE = alices as TeamDefaultsOut
const CAROLS = carols as TeamDefaultsOut
const ANSWERED: TeamDefaultsOut = { ...BEFORE, rows: BEFORE.rows.map((row) => (row.key === 'jira_project' ? { ...row, value: 'SUP', words: 'Support' } : row)) }

describe('a new team default that lands after a switch of account or Act as (C15)', () => {
  it('keeps the list the platform answered for the person who pressed, and leaves the one they now act as alone', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(settingsKeys.teamDefaults(ALICE), BEFORE)
    queryClient.setQueryData(settingsKeys.teamDefaults(AS_CAROL), CAROLS)

    await pressedThenSwitched(queryClient, (scope) => setTeamDefaultOptions({} as ApiClient, queryClient, scope), ANSWERED, { key: 'jira_project', value: 'SUP' })

    expect(queryClient.getQueryData(settingsKeys.teamDefaults(ALICE))).toEqual(ANSWERED)
    expect(queryClient.getQueryData(settingsKeys.teamDefaults(AS_CAROL))).toEqual(CAROLS)
    expect(queryClient.getQueryState(settingsKeys.teamDefaults(AS_CAROL))?.isInvalidated).toBe(false)
  })
})
