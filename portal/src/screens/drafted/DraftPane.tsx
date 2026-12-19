import { Fragment, useState } from 'react'
import { useDrafted } from '../../api/draftedQueries'
import type { DraftedWorkflowView } from '../../api/types'
import { Button } from '../../ui/Button'
import { DISCARDED_WORDS, draftedPill, notDraftedWords, revisionWords } from './drafted'
import { DraftPill } from '../home/Building'
import { DRAFT_TABS, openingTab, tabsNeedingYou, type DraftTabId } from './draftTabs'
import { Elapsed, Foot, piecesOf, ProblemLine, statusOf, useDraftWork, useLife } from './DraftParts'
import styles from './DraftPane.module.css'

/** Said under the Checks tab while nothing has been tried and no fix is offered. */
export const NO_CHECK_YET = 'There is no check result yet.'

/**
 * The newest revision of a drafted workflow, beside the chat (ADR 0081, point 7): its head, four tabs, and at the foot the status line
 * and the one button. Every tab stays drawn, so what the person typed in the settings is never lost by looking at another tab.
 */
function Workspace({ view }: { view: DraftedWorkflowView }) {
  const work = useDraftWork(view)
  const life = useLife(view)
  const [tab, setTab] = useState<DraftTabId>(() => openingTab(view))
  const pieces = piecesOf(view, work)
  const needing = tabsNeedingYou(view, work.ask.edits)
  const pill = draftedPill(view.state, life)
  const nothingChecked = view.simulation == null && view.refinement == null
  return (
    <div className={styles['pane']}>
      <div className={styles['head']}>
        <span className={styles['version']}>{revisionWords(view.revision)}</span>
        {pill ? <DraftPill label={pill.label} tone={pill.tone} /> : null}
      </div>
      <div className={styles['tabs']} role="group" aria-label="Draft sections">
        {DRAFT_TABS.map(({ id, label }) => (
          <button key={id} type="button" aria-pressed={tab === id} onClick={() => setTab(id)}>
            {label}
            {needing.has(id) ? (
              <>
                <span className={styles['dot']} aria-hidden="true" />
                <span className="visually-hidden"> (needs you)</span>
              </>
            ) : null}
          </button>
        ))}
      </div>
      <div className={styles['views']}>
        {DRAFT_TABS.map(({ id, sections }) => (
          <div key={id} className={styles['view']} hidden={tab !== id} data-tab={id}>
            {sections.map((section) => (
              <Fragment key={section}>{pieces[section]}</Fragment>
            ))}
            {id === 'checks' && nothingChecked ? <p className="muted">{NO_CHECK_YET}</p> : null}
          </div>
        ))}
      </div>
      <div className={styles['bar']} data-bar>
        <ProblemLine work={work} />
        <span className={styles['status']}>{statusOf(view, work)}</span>
        <span className={styles['actions']}>
          <Foot view={view} send={work.send} onProblem={work.setProblem} />
        </span>
      </div>
    </div>
  )
}

/** The draft the side panel shows. While a newer revision is being drafted, or after a discard, it says so in place of the tabs. */
export function DraftPane({ id }: { id: string }) {
  const query = useDrafted(id)
  const view = query.data
  if (view === undefined) {
    return query.isError ? (
      <p className="muted" role="alert">
        I couldn’t read the draft. <Button onClick={() => void query.refetch()}>Try again</Button>
      </p>
    ) : (
      <p className="muted" role="status">
        Reading the draft
      </p>
    )
  }
  if (view.state === 'discarded') return <p className="muted">{DISCARDED_WORDS}</p>
  if (view.state === 'drafting') return <Elapsed since={Date.parse(view.started_at)} />
  if (view.state === 'not_drafted') return <p className="muted">{notDraftedWords(view.said ?? null)}</p>
  return <Workspace key={view.revision} view={view} />
}
