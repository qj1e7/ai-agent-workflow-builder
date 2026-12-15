import { PageHead } from './PageHead'

export const ASK_HEADING = 'Ask an Admin to add you'

/** The sign-in worked, but no Admin has put this person on the People list yet (ADR 0069). */
export function AskToBeAdded({ display }: { display: string }) {
  return (
    <>
      <PageHead
        heading={ASK_HEADING}
        lead={`You are signed in as ${display}, but you are not on the People list yet. An Admin on the team can add you. Once they have, reload this page.`}
      />
    </>
  )
}
