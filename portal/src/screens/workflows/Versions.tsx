import { useId, useState } from 'react'
import type { UseCaseView, VersionView } from '../../api/types'
import { useErrorWords } from '../../api/context'
import { useGoBack } from '../../api/changeQueries'
import { useRollback, useVersions } from '../../api/workflowQueries'
import { Button } from '../../ui/Button'
import { needsWords } from '../drafted/drafted'
import { backToVersionToast, goingBackToast } from './n8nChange'
import { versionLine } from './workflow'
import styles from './Workflows.module.css'
import pageList from '../../shell/PageList.module.css'
import { Tile } from '../../ui/Tile'
import { ProtoClock, ProtoDone } from '../../ui/protoIcons'

interface VersionsProps {
  readonly useCase: UseCaseView
  readonly now: Date
  readonly nameOf: (id: string) => string
  /** Only an Operator rolls back. */
  readonly operator: boolean
  /** Says what a roll back did, in the page's one message. */
  readonly say: (words: string) => void
}

/**
 * Versions, as the sketch draws them: a section beside Recent runs with a row for each, "Version 3, in use" and what changed. An Operator can roll an
 * n8n workflow back to any version but the one in use, which publishes it again as a new version. A change of when it runs is
 * undone on the chat's edit card, so a workflow on the shared n8n workflow shows no Roll back. Nor does one someone has open in
 * n8n, where the platform would refuse it. A draft lists its versions too, so an edit kept from the sandbox shows, with none in
 * use and no Roll back, which the platform refuses for a draft (walk, 12 Dec 2026).
 *
 * A version that needs two Approvers says so before the press (ADR 0070). Roll back then opens a change that holds it, and the page's
 * change banner takes it on from there. Nothing goes live on that press.
 */
export function Versions({ useCase, now, nameOf, operator, say }: VersionsProps) {
  const versions = useVersions(useCase.use_case_id, useCase.version)
  const rollback = useRollback()
  const goBack = useGoBack(useCase.use_case_id)
  const busy = rollback.isPending || goBack.isPending
  const words = useErrorWords()
  const [problem, setProblem] = useState<string | null>(null)
  const [pressed, setPressed] = useState<number | null>(null)
  const headingId = useId()
  const draft = useCase.state === 'draft'
  if (useCase.version < 2) return null
  const rollBackTo = (version: VersionView) => {
    if (busy) return
    setPressed(version.version)
    const onError = (error: unknown) => setProblem(words(error))
    if (version.needs) {
      goBack.mutate(version.version, {
        onSuccess: () => {
          setProblem(null)
          say(goingBackToast(version.version))
        },
        onError,
      })
      return
    }
    rollback.mutate(
      { useCaseId: useCase.use_case_id, version: version.version, inUse: useCase.version, via: 'page' },
      {
        onSuccess: (view) => {
          setProblem(null)
          say(backToVersionToast(version.version, view.version))
        },
        onError,
      },
    )
  }
  return (
    <section className={styles['section']} aria-labelledby={headingId}>
      <h2 id={headingId}>Versions</h2>
      {versions.data ? (
        <ol className={pageList['list']} aria-label="Versions, newest first">
          {versions.data.map((version) => (
            <li key={version.version} data-version={version.version} className={pageList['row']}>
              <Tile tone={version.running ? 'done' : 'blue'} small>
                {version.running ? <ProtoDone size={17} /> : <ProtoClock size={17} />}
              </Tile>
              <span className={pageList['main']}>
                <b>
                  Version {version.version}
                  {version.running ? ', in use' : ''}
                </b>
                <span className={pageList['sub']}>{versionLine(version, now, nameOf)}</span>
                {operator && version.needs ? <span className={pageList['sub']}>{needsWords(version.needs)}</span> : null}
              </span>
              {operator && !draft && !version.running && version.grade ? (
                <span className={styles['rowBtns']}>
                  <Button loading={busy && pressed === version.version} onClick={() => rollBackTo(version)}>
                    Roll back<span className="visually-hidden"> to version {version.version}</span>
                  </Button>
                </span>
              ) : null}
            </li>
          ))}
        </ol>
      ) : versions.isError ? (
        <p>
          The versions could not be loaded. <Button onClick={() => void versions.refetch()}>Try again</Button>
        </p>
      ) : (
        <p className="muted" role="status">
          Loading the versions
        </p>
      )}
      {problem ? (
        <p className={styles['problem']} role="alert">
          {problem}
        </p>
      ) : null}
    </section>
  )
}
