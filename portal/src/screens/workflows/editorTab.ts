/**
 * A tab opened by the press itself, before the platform answers, so no popup blocker stops it. It is cut off from this page at
 * once, then pointed at the editor, or closed when the platform refuses.
 */
export interface EditorTab {
  go(this: void, url: string): void
  close(this: void): void
}

export function openEditorTab(host: Pick<Window, 'open'>): EditorTab | null {
  const tab = host.open('', '_blank')
  if (!tab) return null
  tab.opener = null
  // A browser may hand back the blank page before it has a body. The words are only a courtesy, so the move never waits on them.
  const body = tab.document.body as HTMLElement | null
  if (body) body.textContent = 'Opening n8n…'
  return {
    go: (url) => tab.location.replace(url),
    close: () => tab.close(),
  }
}
