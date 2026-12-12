import { describe, expect, it } from 'vitest'
import type { ApiClient } from './client'
import { VERSIONS_REFRESH_MS, versionsQuery } from './workflowQueries'

describe('the versions list', () => {
  it('reads again on its own, so a change that went live shows as the version in use without a reload', () => {
    const options = versionsQuery({} as ApiClient, 'u', 'uc_1', 3)
    expect(options.refetchInterval).toBe(VERSIONS_REFRESH_MS)
    expect(options.enabled).toBe(true)
  })

  it('reads nothing for a workflow at version 1', () => {
    expect(versionsQuery({} as ApiClient, 'u', 'uc_1', 1).enabled).toBe(false)
  })
})
