import type { ReactNode } from 'react'
import { useN8nLogin } from '../../api/settingsQueries'
import styles from './N8nLoginHint.module.css'

/** Under every button that opens the sandbox n8n: the Portal and n8n sign in separately. */
export const opensInN8nAs = (login: string): string => `Opens in n8n as ${login}.`

/**
 * A button that opens the sandbox n8n, with the n8n login it opens as under it, so the person knows which account to sign in
 * with. Nothing is drawn under the button while the platform does not know the login.
 */
export function WithN8nLogin({ children }: { children: ReactNode }) {
  const login = useN8nLogin()
  return (
    <div className={styles['wrap']}>
      {children}
      {login ? (
        <p className={styles['hint']} data-n8n-hint>
          {opensInN8nAs(login)}
        </p>
      ) : null}
    </div>
  )
}
