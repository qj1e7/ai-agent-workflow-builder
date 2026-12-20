import { describe, expect, it } from 'vitest'
import { activeTab } from './NeedsBlock'

/** Desktop review F26: a refresh leaves one row, and the tab chosen before must not keep hiding it once the tabs are gone. */
describe('Needs you’s filter when one row is left', () => {
  it('goes back to All when the tabs are gone, and keeps the chosen tab while they show', () => {
    expect(activeTab('Issues', 1)).toBe('All')
    expect(activeTab('Issues', 0)).toBe('All')
    expect(activeTab('Issues', 2)).toBe('Issues')
  })
})
