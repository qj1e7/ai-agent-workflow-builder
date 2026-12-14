import type { Me } from './types'

export const isOperator = (person: Me | null | undefined) => person?.roles.includes('operator') === true

export const isApprover = (person: Me | null | undefined) => person?.roles.includes('approver') === true

/** An Admin changes Settings and who has which role (ADR 0069). */
export const isAdmin = (person: Me | null | undefined) => person?.roles.includes('admin') === true

/** Signed in, but no Admin has put them on the People list, so the platform refuses them everything else. */
export const notOnTheList = (person: Me | null | undefined) => person?.on_list === false
