import type { Me } from './types'

export const isOperator = (person: Me | null | undefined) => person?.roles.includes('operator') === true

export const isApprover = (person: Me | null | undefined) => person?.roles.includes('approver') === true

/**
 * Who may change Settings: an Admin (ADR 0069, section 2). The Portal's one copy of platform-api's may_change_settings, so every
 * screen that offers a Settings change asks this, never a role of its own.
 */
export const canChangeSettings = (person: Me | null | undefined): boolean => person?.roles.includes('admin') === true

/** Signed in, but no Admin has put them on the People list, so the platform refuses them everything else. */
export const notOnTheList = (person: Me | null | undefined) => person?.on_list === false
