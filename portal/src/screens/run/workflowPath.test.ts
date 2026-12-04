import { describe, expect, it } from 'vitest'
import { workflowPath } from '../workflows/workflow'

describe('the link named for the workflow on its run page', () => {
  it('goes to that workflow, never to the list', () => {
    expect(workflowPath({ use_case_id: 'uc_01JB9' })).toBe('/workflows/uc_01JB9')
  })
})
