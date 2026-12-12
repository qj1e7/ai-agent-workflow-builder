import { describe, expect, it } from 'vitest'
import { openEditorTab } from './editorTab'

describe('the tab a sandbox editor opens in', () => {
  function host(blocked = false) {
    const tab = { opener: {} as unknown, closed: false, went: null as string | null, document: { title: '', body: { textContent: '' } }, location: { replace: (url: string) => (tab.went = url) }, close: () => (tab.closed = true) }
    return { tab, open: () => (blocked ? null : (tab as unknown as Window)) }
  }

  it('opens from the press itself, cut off from the Portal at once, and goes to the editor once the platform answers', () => {
    const { tab, open } = host()
    const editor = openEditorTab({ open })
    expect(tab.opener, 'the editor never reaches back to the Portal').toBeNull()
    expect(tab.document.body.textContent).toBe('Opening n8n…')
    editor?.go('https://n8n.example/workflow/wf1')
    expect(tab.went).toBe('https://n8n.example/workflow/wf1')
  })

  it('closes the tab when the platform refuses, and gives nothing when the browser blocked it', () => {
    const { tab, open } = host()
    openEditorTab({ open })?.close()
    expect(tab.closed).toBe(true)
    expect(openEditorTab(host(true))).toBeNull()
  })
})
