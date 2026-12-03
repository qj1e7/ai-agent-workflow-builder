import { Canvas } from '../../ui/Canvas'
import { IconCheck } from '../../ui/icons'
import { canvasOf, checksOf, draftPill, shownOf, statusOf } from './build'
import { DraftPill, useBuilt } from './Building'
import runStyles from '../run/RunPage.module.css'
import styles from './SetupCard.module.css'

/** The capability registry has no entry for n8n's node allow list yet, so the footnote keeps only what holds without it (plan E3). */
const FOOTNOTE = 'The builder saves a draft. It can’t publish by itself.'

/**
 * The build, beside the chat: the workflow's blocks as the builder lays them out, appearing as the build log says, then where Deploy
 * to live stands in the card's own words. The status line and the checks are the log's and the deploy's words, and On waits for the platform.
 */
export function BuildPanel({ id }: { id: string }) {
  const { setUp, useCase, replay, stage, lines } = useBuilt(id)
  if (!setUp) return <p className="muted">This set-up was made in an earlier visit. Open the workflow from Workflows to see it.</p>
  const { created } = setUp
  const log = created.build_log ?? []
  const blocks = created.blocks ?? []
  const shown = shownOf(log, replay.lines, replay.done)
  const on = stage.kind === 'on'
  const canvas = canvasOf(blocks, log, shown, on)
  const checks = checksOf(replay.lines)
  const pill = draftPill(stage)
  return (
    <div className={runStyles['panelView']}>
      <div className={runStyles['head']}>
        <p className={runStyles['kind']}>{on ? `Set up. Version ${String(useCase?.version ?? created.version)}.` : 'Setting it up…'}</p>
        <DraftPill label={pill.label} tone={pill.tone} />
      </div>
      <p className="muted" role="status">
        {statusOf(stage, replay.lines, { version: useCase?.version ?? created.version }, lines)}
      </p>
      {blocks.length > 0 ? <Canvas blocks={blocks} name={useCase?.name ?? 'The workflow'} nodes={canvas.nodes} edges={canvas.edges} /> : null}
      {checks.length > 0 ? (
        <ul className={styles['checks']} aria-label="Checks">
          {checks.map((check) => (
            <li key={check.text} data-ok={check.ok || undefined}>
              <IconCheck size={15} />
              {check.text}
            </li>
          ))}
        </ul>
      ) : null}
      <p className={styles['footnote']}>{FOOTNOTE}</p>
    </div>
  )
}
