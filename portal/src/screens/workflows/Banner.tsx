import type { ReactNode } from 'react'
import { Button, ButtonLink } from '../../ui/Button'
import { FROM_LIST } from '../../ui/fromList'
import { Note as UiNote } from '../../ui/Note'
import { ButtonPlay, ProtoAlert, ProtoDone, ProtoInfo, ProtoStop } from '../../ui/protoIcons'
import type { Icon } from '../../ui/icons'
import { SAVE_AGAIN, UNDO } from './n8nChange'
import { DEPLOY_AGAIN, OPEN_THE_APPROVAL } from '../drafted/drafted'
import { putBackButton, type Banner } from './workflow'
import styles from './Workflows.module.css'

const BANNER_ICON: Record<Banner['tone'], Icon | null> = { ok: ProtoDone, wait: ProtoAlert, bad: ProtoStop, off: ProtoInfo, new: null }

type Action = NonNullable<Banner['action']>

/** The banner's actions that are the state's main one. The page draws no other primary button beside them. */
const PRIMARY: ReadonlySet<Action['kind']> = new Set(['resume', 'decide', 'resave', 'putback', 'deployagain'])

/** The actions that sit in the page's title row, beside Change and Pause, instead of in a banner. */
export const titleRowAction = (action: Banner['action']): action is Extract<NonNullable<Banner['action']>, { kind: 'resume' | 'decide' | 'open' }> =>
  action !== null && (action.kind === 'resume' || action.kind === 'decide' || action.kind === 'open')

/**
 * Whether the banner says nothing the page does not already say. The state mark says On, Paused or Needs you, the title row holds the
 * action for a run or a pause, Next run says when, and Recent runs says how the last run went, so only what none of them says stays:
 * a refused write, a version that needs a fix, one deleted in n8n, a workflow that could not move to n8n.
 */
export function bannerRepeatsThePage(banner: Banner, useCase: { readonly state: string; readonly deleted_in_n8n_at?: string | null }): boolean {
  if (titleRowAction(banner.action) || banner.tone === 'ok') return true
  return banner.tone === 'off' && useCase.state === 'paused' && !useCase.deleted_in_n8n_at
}

export const leadsThePage = (action: Banner['action']): boolean => action !== null && PRIMARY.has(action.kind)

interface BannerViewProps {
  readonly banner: Banner
  readonly resuming: boolean
  readonly onResume: () => void
  /** Presses Undo or Save the schedule again. The page asks the platform. */
  readonly onRepublish?: (action: Extract<NonNullable<Banner['action']>, { kind: 'undo' | 'resave' }>) => void
  readonly republishing?: boolean
  /** Presses Put back the approved version. The page asks the platform. */
  readonly onPutBack?: () => void
  readonly puttingBack?: boolean
  /** Presses Deploy to live again. The page asks the platform. */
  readonly onDeployAgain?: () => void
  readonly deployingAgain?: boolean
  /** Make a sandbox copy to change, the second action beside Put back, which the page draws with what the platform offers this person. */
  readonly sandboxCopy?: ReactNode
}

interface ButtonProps {
  readonly action: NonNullable<Banner['action']>
  readonly resuming: boolean
  readonly onResume: () => void
  readonly onRepublish: NonNullable<BannerViewProps['onRepublish']>
  readonly republishing: boolean
  readonly onPutBack: () => void
  readonly puttingBack: boolean
  readonly onDeployAgain: () => void
  readonly deployingAgain: boolean
  readonly sandboxCopy: ReactNode
}

/** A stop opens its run, as in the sketch. Retry and the troubleshooter's answers are on the run. */
function BannerButton({ action, resuming, onResume, onRepublish, republishing, onPutBack, puttingBack, onDeployAgain, deployingAgain, sandboxCopy }: ButtonProps) {
  const variant = leadsThePage(action) ? 'primary' : 'secondary'
  switch (action.kind) {
    case 'resume':
      return (
        <Button variant={variant} icon={ButtonPlay} data-place="switch" loading={resuming} onClick={onResume}>
          Resume
        </Button>
      )
    case 'decide':
      return (
        <ButtonLink to={`/runs/${action.runId}`} state={FROM_LIST} variant={variant}>
          Review and decide
        </ButtonLink>
      )
    case 'undo':
      return (
        <Button variant={variant} loading={republishing} onClick={() => onRepublish(action)}>
          {UNDO}
        </Button>
      )
    case 'resave':
      return (
        <Button variant={variant} loading={republishing} onClick={() => onRepublish(action)}>
          {SAVE_AGAIN}
        </Button>
      )
    case 'open':
      return (
        <ButtonLink to={`/runs/${action.runId}`} state={FROM_LIST} variant={variant}>
          Open the run
        </ButtonLink>
      )
    case 'deployagain':
      return (
        <div className={styles['bannerButtons']}>
          <Button variant={variant} loading={deployingAgain} onClick={onDeployAgain}>
            {DEPLOY_AGAIN}
          </Button>
        </div>
      )
    case 'putback':
      return (
        <div className={styles['bannerButtons']}>
          <Button variant={variant} loading={puttingBack} onClick={onPutBack}>
            {putBackButton(action.of)}
          </Button>
          {sandboxCopy}
        </div>
      )
  }
}

/** One sentence on the state and the one action that moves it on. The tone is also in the words, never in colour alone. */
export function StatusBanner({ banner, resuming, onResume, onRepublish = () => undefined, republishing = false, onPutBack = () => undefined, puttingBack = false, onDeployAgain = () => undefined, deployingAgain = false, sandboxCopy = null }: BannerViewProps) {
  const Mark = BANNER_ICON[banner.tone]
  const { action } = banner
  return (
    <div className={styles['banner']} data-tone={banner.tone}>
      <span className={styles['bannerMark']}>{Mark ? <Mark size={18} /> : null}</span>
      <p>{banner.text}</p>
      {banner.moved || banner.notes || banner.link ? (
        <div className={styles['bannerMore']}>
          {banner.moved && banner.moved.length > 0 ? (
            <ul aria-label="What changed">
              {banner.moved.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : null}
          {(banner.notes ?? []).map((note) => (
            <p key={note.words} role={note.tone === 'ok' ? undefined : 'status'}>
              {note.words}
            </p>
          ))}
          {banner.link ? <ButtonLink to={banner.link}>{OPEN_THE_APPROVAL}</ButtonLink> : null}
        </div>
      ) : null}
      {action ? <BannerButton action={action} resuming={resuming} onResume={onResume} onRepublish={onRepublish} republishing={republishing} onPutBack={onPutBack} puttingBack={puttingBack} onDeployAgain={onDeployAgain} deployingAgain={deployingAgain} sandboxCopy={sandboxCopy} /> : null}
    </div>
  )
}

/** A short fact about the workflow that needs no box: a small mark and one line. */
export function Note({ children }: { children: ReactNode }) {
  return (
    <UiNote>
      <ProtoInfo size={18} />
      <div>{children}</div>
    </UiNote>
  )
}
