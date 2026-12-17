import { useEffect, useState } from 'react'
import styles from '../ui/ErrorBoundary.module.css'

export type Handed = 'handing' | 'taken' | 'nobody'

export const HANDED_WORDS: Readonly<Record<Handed, string>> = {
  handing: 'Passing this on to the other tab.',
  taken: 'You can close this tab. The platform carries on in the other one.',
  nobody: 'Nothing is waiting for this sign-in. Start again on Settings, Systems.',
}

export function ReturnView({ handed }: { handed: Handed }) {
  return (
    <main className={styles['screen']}>
      <h1>Signing in</h1>
      <p role="status">{HANDED_WORDS[handed]}</p>
    </main>
  )
}

/** The page a provider sends people back to. It shows nothing of the answer, and closes once a tab of ours has it. */
export function ReturnPage({ handing, close }: { handing: Promise<boolean>; close: () => void }) {
  const [handed, setHanded] = useState<Handed>('handing')
  useEffect(() => {
    void handing.then((taken) => {
      setHanded(taken ? 'taken' : 'nobody')
      if (taken) close()
    })
  }, [handing, close])
  return <ReturnView handed={handed} />
}
