import type { ReactNode } from 'react'
import type { FaceState } from '../../ui/AgentFace'
import { PlannerBot } from '../../ui/PlannerBot'
import { botOf } from './troubleFace'
import styles from './TroubleCard.module.css'

/**
 * The AI troubleshooter's card under a stop, as Direction B's "Check before doing anything": the blue robot and its name, then its answer, a
 * note where a retry is unsafe, and the one next step. The mood follows the run, and a fix while one runs. It sits right under the
 * status box.
 */
export function TroubleCard({ face, children }: { face: FaceState; children: ReactNode }) {
  return (
    <div className={styles['card']}>
      <div className={styles['head']}>
        <PlannerBot size={30} state={botOf(face)} still />
        <h2 className={styles['who']}>AI troubleshooter</h2>
      </div>
      <div className={styles['body']}>{children}</div>
    </div>
  )
}
