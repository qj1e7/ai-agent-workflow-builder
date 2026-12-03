/** A tab opened now, in the press that asked for it, and sent to its address once that is known. A browser blocks a tab opened after a wait. */
export interface PendingTab {
  go: (url: string) => void
  close: () => void
}

export function openPendingTab(): PendingTab {
  const tab = window.open('', '_blank')
  if (tab) tab.opener = null
  return {
    go: (url) => {
      if (tab && !tab.closed) tab.location.href = url
      else window.open(url, '_blank', 'noopener')
    },
    close: () => tab?.close(),
  }
}
