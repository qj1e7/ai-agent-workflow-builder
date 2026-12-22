import { useId, useState } from 'react'
import { useErrorWords } from '../../api/context'
import { useLatch } from '../../api/latch'
import { useDeleteDraft, useDrafts, useSaveDraft } from '../../api/plannerQueries'
import type { DraftView } from '../../api/types'
import { Button } from '../../ui/Button'
import { IconChevronRight, IconTrash } from '../../ui/icons'
import { Link } from '../../ui/Link'
import { Toast, type ToastMessage } from '../../ui/Toast'
import { DiscardDialog } from '../workflows/Sections'
import { oneLine } from '../workflows/requests'
import { draftPath, savedLeft } from './card'
import { draftWords } from './home'
import styles from './Home.module.css'

export const SAVED_DRAFTS = 'Saved drafts'
/** What the card the person set up says of its saved draft, which Set up didn't remove (I5). */
export const KEPT_DRAFT_STILL_SAVED = `Your saved draft of this card is still under ${SAVED_DRAFTS} on Home. Discard it there.`

const NAME_SHOWN = 80

/** A saved card's row: its name, what it still needs and when it was saved, in the words every saved card's line uses. */
export function savedRow(draft: DraftView, now: Date): { readonly to: string; readonly name: string; readonly sub: string } {
  const saved = draft.content['name']
  const name = typeof saved === 'string' && saved.trim() !== '' ? oneLine(saved, NAME_SHOWN) : null
  const shown = draftWords({ draft_id: draft.draft_id, name, step: draft.step, saved_at: draft.saved_at }, now, savedLeft(draft))
  return { to: draftPath(draft.draft_id), name: shown.name, sub: shown.sub }
}

type Note = { readonly id: number; readonly discarded: DraftView } | { readonly id: number; readonly text: string }

/** Reach the saved list without closing a chat that still contains unsaved work. */
export function DraftSaveProblem({ full, reason, retry }: { full: boolean; reason: string; retry: () => void }) {
  const [opened, setOpened] = useState<Date | null>(null)
  return (
    <div data-save-recovery={full ? 'full' : 'failed'}>
      <p className={styles['problem']} role="alert">{full ? 'Your saved drafts are full. Discard a draft you no longer need to make room.' : reason}</p>
      <div className={styles['buttons']}>
        {full ? (
          <Button aria-expanded={opened !== null} onClick={() => setOpened(opened ? null : new Date())}>
            {opened ? 'Hide saved drafts' : 'Manage saved drafts'}
          </Button>
        ) : null}
        <Button onClick={retry}>Try saving again</Button>
      </div>
      {opened ? <SavedDrafts now={opened} managing /> : null}
    </div>
  )
}

/**
 * Saved drafts (I5, the #416 review): the set-up cards an Operator left unfinished, under the Planner's box on Home. They are not
 * workflows, so Workflows and the rail's count leave them out. A row reopens its card in the chat. Discard asks first, and Undo in
 * the message after puts the draft back as it was saved.
 */
export function SavedDrafts({ now, managing = false }: { now: Date; managing?: boolean }) {
  const list = useDrafts(true)
  const drafts = list.data ?? []
  // Saving and deleting a draft mark the list stale without reading it again, for the card's sake; this list is on screen, so it reads it.
  const reread = () => void list.refetch()
  const deleteDraft = useDeleteDraft()
  const saveDraft = useSaveDraft()
  const latch = useLatch()
  const words = useErrorWords()
  const headingId = useId()
  const [asking, setAsking] = useState<DraftView | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [note, setNote] = useState<Note | null>(null)
  const next = (before: Note | null) => (before?.id ?? 0) + 1

  const discard = (draft: DraftView) =>
    latch.run((settled) =>
      deleteDraft.mutate(draft.draft_id, {
        onSuccess: () => {
          setAsking(null)
          setNote((before) => ({ id: next(before), discarded: draft }))
          reread()
        },
        onError: (error) => setProblem(`Could not discard it. ${words(error)}`),
        onSettled: settled,
      }),
    )

  const putBack = (draft: DraftView) =>
    latch.run((settled) =>
      saveDraft.mutate(
        { draftId: draft.draft_id, draft: { step: draft.step, content: draft.content, put_back: { created_at: draft.created_at, saved_at: draft.saved_at } } },
        {
          onSuccess: () => {
            setNote((before) => ({ id: next(before), text: `Put back ${savedRow(draft, now).name}.` }))
            reread()
          },
          onError: (error) => setNote((before) => ({ id: next(before), text: `Could not put it back. ${words(error)}` })),
          onSettled: settled,
        },
      ),
    )

  const message: ToastMessage | null =
    note === null
      ? null
      : 'discarded' in note
        ? { id: note.id, text: `Discarded ${savedRow(note.discarded, now).name}.`, undo: { busy: saveDraft.isPending, onPress: () => putBack(note.discarded) } }
        : { id: note.id, text: note.text }
  const toast = <Toast inline message={message} onDismiss={() => setNote(null)} focusAfter={() => document.getElementById('planner-box')} />

  if (managing && list.isPending) return <p role="status">Checking saved drafts…</p>
  if (managing && list.isError) return <p role="alert">I couldn’t read your saved drafts. <Button onClick={reread}>Try again</Button></p>
  if (drafts.length === 0) return message ? toast : null
  return (
    <section className={styles['saved']} aria-labelledby={headingId}>
      <h2 id={headingId} className={styles['savedHead']}>
        {SAVED_DRAFTS}
      </h2>
      {toast}
      <ul className={styles['savedRows']}>
        {drafts.map((draft) => {
          const row = savedRow(draft, now)
          const label = (
            <span>
              <span className={styles['rowName']}>{row.name}</span>
              <span className={styles['rowSub']}>{row.sub}</span>
            </span>
          )
          return (
            <li key={draft.draft_id} className={styles['savedRow']} data-saved-draft={draft.draft_id}>
              {managing ? (
                <span className={styles['rowLink']}>{label}</span>
              ) : (
                <Link to={row.to} className={styles['rowLink']}>
                  {label}
                  <IconChevronRight size={16} />
                </Link>
              )}
              <Button
                small
                icon={IconTrash}
                aria-label={`Discard ${row.name}`}
                onClick={() => {
                  setProblem(null)
                  setAsking(draft)
                }}
              >
                Discard
              </Button>
            </li>
          )
        })}
      </ul>
      {asking ? <DiscardDialog name={savedRow(asking, now).name} busy={deleteDraft.isPending} problem={problem} onClose={() => setAsking(null)} onConfirm={() => discard(asking)} /> : null}
    </section>
  )
}
