import { afterEach, describe, expect, it, vi } from 'vitest'
import { openPendingTab } from './newTab'

afterEach(() => vi.unstubAllGlobals())

describe('openPendingTab', () => {
  it('opens the tab at once and sends it to the address later', () => {
    const tab = { opener: 'x' as unknown, closed: false, close: vi.fn(), location: { href: '' } }
    const open = vi.fn(() => tab)
    vi.stubGlobal('window', { open })
    const pending = openPendingTab()
    expect(open).toHaveBeenCalledTimes(1)
    expect(tab.opener).toBeNull()
    pending.go('http://sandbox.test/workflow/1')
    expect(tab.location.href).toBe('http://sandbox.test/workflow/1')
    expect(open).toHaveBeenCalledTimes(1)
  })

  it('closes the tab when the answer is an error', () => {
    const tab = { opener: null, closed: false, close: vi.fn(), location: { href: '' } }
    vi.stubGlobal('window', { open: vi.fn(() => tab) })
    openPendingTab().close()
    expect(tab.close).toHaveBeenCalled()
  })

  it('opens the address in a new tab when the browser gave no tab', () => {
    const open = vi.fn(() => null)
    vi.stubGlobal('window', { open })
    openPendingTab().go('http://sandbox.test/x')
    expect(open).toHaveBeenLastCalledWith('http://sandbox.test/x', '_blank', 'noopener')
  })
})
