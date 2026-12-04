import { describe, expect, it } from 'vitest'
import { workflowPath } from './place'

describe('the link named for the workflow on its run page', () => {
  it('goes to that workflow, never to the list', () => {
    expect(workflowPath('uc_01JB9')).toBe('/workflows/uc_01JB9')
  })
})
