import type { ReactNode } from 'react'
import { useMyN8n, useN8nLogin } from '../../api/settingsQueries'
import styles from './N8nLoginHint.module.css'

/** The link n8n sent for setting this person's own password, beside a refusal that asks for it. */
export const SET_N8N_PASSWORD = 'Set your n8n password'

/**
 * The link to set your n8n password, right where Open in n8n stopped for want of one, so nobody has to find Settings, People.
 * It opens n8n's own page in a new tab. Under Act as there is none: only the person themselves sets it (ADR 0069, section 5).
 */
export function SetN8nPasswordLink({ href }: { href: string }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" data-set-n8n-password>
      {SET_N8N_PASSWORD}
      <span className="visually-hidden"> (opens in a new tab)</span>
    </a>
  )
}

/**
 * After a refusal to open n8n: the link to set your own n8n password, when that is what the refusal asks for. It reads `/me/n8n` only
 * once a refusal shows, and shows the link only when the refusal is, word for word, the reason `/me/n8n` gives for your own account,
 * so it never follows another problem. Under Act as, `/me/n8n` is still your own account and the refusal names the other person's, so
 * no link shows: only they set their password (ADR 0069, section 5).
 */
export function SetN8nPasswordAfter({ problem }: { problem: string }) {
  const mine = useMyN8n(true).data
  const link = mine?.account === 'invited' && mine.why_not === problem ? (mine.set_password_url ?? null) : null
  return link ? (
    <>
      {' '}
      <SetN8nPasswordLink href={link} />
    </>
  ) : null
}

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
