import { ApiError } from "../../api/client";
import type {
  ConnectionItem,
  FieldOut,
  KeyState,
  OfferedOut,
  SystemFormOut,
  SystemId,
  SystemOut,
  WayOut,
} from "../../api/types";
import { lineWhen, runWhen } from "../workflows/times";
import type { LogoKind, SystemIcon } from "./marks";

export type Health = "ok" | "warn" | "off";

/** "Today, 9:00" reads "today, 9:00" in the middle of a sentence. */
const when = (iso: string, now: Date) =>
  runWhen(iso, now).replace(/^Today/, "today");

/** The sketch writes a time as "today 10:02", with no comma. */
export const sketchWhen = (iso: string, now: Date) =>
  when(iso, now).replace(", ", " ");

const dot = (words: string) => (/[.!?]$/.test(words) ? words : `${words}.`);

export interface ConnectionWords {
  readonly label: string;
  readonly health: Health;
  readonly text: string;
  /** A key that runs out soon still works: the card says so and keeps this as a note. */
  readonly note: string | null;
  /** When the result shown was found, in words. Null when nothing has been tried with the address and key in use now. */
  readonly checked: string | null;
}

const SAYS: Record<
  Exclude<ConnectionItem["state"], "working" | "not_checked">,
  { label: string; health: Health }
> = {
  needs_attention: { label: "Needs attention", health: "warn" },
  not_answering: { label: "Not working right now", health: "warn" },
  not_set_up: { label: "Not set up", health: "off" },
};

/** Words for a connection Home lists as needing someone. The text is the platform's own plain words, not a guess. */
export function connectionWords(
  connection: ConnectionItem,
  now: Date,
): ConnectionWords {
  const checked = connection.checked_at
    ? `Checked ${when(connection.checked_at, now)}`
    : null;
  const fix = connection.fix ? ` ${dot(connection.fix)}` : "";
  const problem = dot(
    connection.problem ?? `${connection.name} needs attention.`,
  );
  if (connection.state === "working") {
    return {
      label: "Working",
      health: "ok",
      text: `${connection.name} is working.`,
      note: connection.expires_at ? `${problem}${fix}` : null,
      checked,
    };
  }
  if (connection.state === "not_checked") {
    return {
      label: "Not checked",
      health: "off",
      text: dot(
        connection.problem ?? `${connection.name} has not been checked yet.`,
      ),
      note: null,
      checked,
    };
  }
  // When it last worked says when the trouble started, as Home and How it works say it (#476).
  const last = connection.last_ok_at
    ? ` Last seen working ${when(connection.last_ok_at, now)}.`
    : "";
  return {
    ...SAYS[connection.state],
    text: `${problem}${last}${fix}`,
    note: null,
    checked,
  };
}

/** One word for each state, here and everywhere a system's state is said. */
export const STATE_WORD: Readonly<Record<KeyState, string>> = {
  working: "Working",
  not_working: "Not working",
  not_tested: "Not tested",
};

export const STATE_HEALTH: Readonly<Record<KeyState, Health>> = {
  working: "ok",
  not_working: "warn",
  not_tested: "off",
};

const ICON: Readonly<Record<SystemId, SystemIcon>> = {
  jira: "write",
  gitlab: "code",
  teams: "msg",
  slack: "msg",
  servicenow: "write",
  zendesk: "msg",
  confluence: "book",
  sheets: "book",
  notion: "book",
  airtable: "book",
  pagerduty: "write",
  hubspot: "write",
  outlook: "msg",
  linear: "write",
  asana: "write",
  trello: "write",
  salesforce: "write",
  datadog: "code",
  sentry: "code",
  postgres: "code",
  github: "code",
};

/** Whether an id the platform named is one of the systems the form can add or fix. */
export const isSystemId = (id: string): id is SystemId =>
  Object.hasOwn(ICON, id);

export const iconOf = (system: SystemId): SystemIcon => ICON[system];

const LOGO: Readonly<Partial<Record<SystemId, LogoKind>>> = {
  github: "github",
  jira: "jira",
  teams: "teams",
  confluence: "book",
  sheets: "list",
};

/** The mark on a system's tile: its own logo where Direction B draws one, the flow mark for the rest. */
export const logoOf = (system: SystemId): LogoKind => LOGO[system] ?? "flow";

/** The system's tile tone: GitHub and Jira have their own, every other one is blue. */
export const toneOf = (system: SystemId): "github" | "jira" | "blue" =>
  system === "github" ? "github" : system === "jira" ? "jira" : "blue";

/** The line under a system's name, as Direction B writes it: the account, then where it is. */
export function accountLine(
  system: Pick<SystemOut, "address" | "account">,
): string | null {
  const parts = [system.account, system.address].filter(
    (part): part is string => part !== null && part !== "",
  );
  return parts.length > 0 ? parts.join(" · ") : null;
}

export const SYSTEMS_PATH = "/settings?tab=systems";
export const ADD_SYSTEM_PATH = `${SYSTEMS_PATH}&add=1`;

export const OPERATORS_WORDS =
  "Any Admin can add, update, fix or remove a system. Nobody sees a key after it is saved.";
export const READ_ONLY_WORDS =
  "Everyone can see if a system works. Admins add, update, fix and remove them.";
export const CHECK_READS_WORDS =
  "A check only reads, so it never changes anything.";
export const VAULT_WORDS =
  "It goes straight to the platform’s vault. Nobody sees it again, not even you.";
export const STOP_ANYTIME_WORDS =
  "You can stop at any step. Nothing is saved until you press Test and save.";
/** Testing a key also saves it, so the button and this line say so before the click (F13). */
export const TEST_SAVES_WORDS =
  "Test and save tests the key, then saves it. A key that fails its test is not saved. If n8n has no test for this system, you are asked before the key is saved.";
/** Asked when nothing can test a key, before the platform keeps it (F13). */
export const UNTESTED_ASK_WORDS =
  "This system can’t be tested. Save the key anyway? It shows as Not tested.";
export const PICK_WORDS =
  "Pick the one you want workflows to use. n8n tells us what it needs.";
export const NOTHING_YET = "Nothing yet";
export const SET_IN_SETTINGS_WORDS =
  "Set in the platform’s settings, not here.";
export const APPROVED_CHANGES_WORDS =
  "The account our Make the approved changes block writes with.";

/** What the Changes row of a system's card says when its own key changes nothing but approved changes are written there through another account. */
export const changesElsewhereWords = (name: string): string =>
  `None with this key. See ${name}.`;

/** "Added by Alice, today 10:02." or, for a system the platform's own settings gave, when that was true. Then who updated it. */
export function addedLine(system: SystemOut, now: Date): string {
  const added =
    system.from_settings || !system.added_by_name
      ? "Added when the platform was set up."
      : `Added by ${system.added_by_name}, ${sketchWhen(system.added_at, now)}.`;
  const updated =
    system.updated_by_name && system.updated_at
      ? ` Updated by ${system.updated_by_name}, ${sketchWhen(system.updated_at, now)}.`
      : "";
  const checked = system.tested_at
    ? ` Checked ${sketchWhen(system.tested_at, now)}.`
    : "";
  return `${added}${updated}${checked}`;
}

/** The systems a deploy record names for a Tell's place. Each goes by the Teams flow Settings, Teams posts names (ADR 0063). */
export const TELL_SYSTEMS: ReadonlySet<string> = new Set([
  "Teams",
  "email",
  "Teams and email",
]);

/**
 * "Key renewed by Carol, today 10:02." A renewal pauses nothing (ADR 0061), so the deploy card and each workflow that uses the system say it.
 * A Tell's place has no key: its Teams address was renewed (ADR 0063, section 5).
 */
export const renewedWords = (
  by: string,
  at: string,
  now: Date,
  system = "",
): string =>
  `${TELL_SYSTEMS.has(system) ? "Teams address" : "Key"} renewed by ${by}, ${sketchWhen(at, now)}.`;

/**
 * What the card says about the day a token ends, or the secret of the app behind a sign-in, as an Admin gave it. The platform says when it is soon, as Home's
 * row does. Null where nobody was asked.
 */
export function tokenEndWords(
  system: Pick<
    SystemOut,
    "key_ends" | "key_ends_on" | "key_ends_soon" | "key_ends_with_app"
  >,
  now: Date,
): string | null {
  const what = system.key_ends_with_app ? "app’s secret" : "token";
  if (system.key_ends === "never") return `The ${what} has no end date.`;
  if (system.key_ends === "unknown")
    return `Nobody said when the ${what} ends, so no warning comes first.`;
  if (!system.key_ends_on) return null;
  const noon = `${system.key_ends_on}T12:00:00Z`;
  const day = lineWhen(noon, now);
  if (day.startsWith("Today"))
    return `The ${what} ends today. Add a new one now.`;
  if (new Date(noon) < now)
    return `The ${what}’s end date was ${day}. Add a new one now.`;
  return system.key_ends_soon
    ? `The ${what} ends on ${day}. Add a new one before then.`
    : `The ${what} ends on ${day}.`;
}

/** Where a system's key points, then who it signs in as. */
export function whereLine(
  system: Pick<SystemOut, "address" | "account">,
): string | null {
  const parts = [system.address, system.account].filter(
    (part): part is string => part !== null && part !== "",
  );
  return parts.length > 0 ? parts.join(" · ") : null;
}

export function healthWords(
  added: readonly Pick<SystemOut, "state">[],
): string {
  if (added.length === 0) return "No systems added yet.";
  return `${added.filter((system) => system.state === "working").length} of ${added.length} working.`;
}

/** A system that wants someone is one that does not work. One not tested is not a problem to fix. */
export const systemsNeedYou = (
  added: readonly Pick<SystemOut, "state">[] | undefined,
): boolean => (added ?? []).some((system) => system.state === "not_working");

export interface PickerRow {
  readonly system: SystemId;
  readonly name: string;
  readonly icon: SystemIcon;
  /** Why this one can't be picked: it is added, or n8n needs something first. Null when it can be picked. */
  readonly reason: string | null;
}

export const ADDED = "Added";

/** Why Systems doesn't list GitHub until someone adds it: our blocks and the agents read public repositories with no key. */
export const GITHUB_WITH_NO_KEY =
  "GitHub isn’t listed because workflows read public GitHub repositories with no key. Add it to read private ones.";

/** The systems whose names hold what was typed, the ones to pick first and the added ones last. */
export function pickerRows(
  offered: readonly OfferedOut[],
  query: string,
): readonly PickerRow[] {
  const q = query.trim().toLowerCase();
  return offered
    .filter((entry) => entry.name.toLowerCase().includes(q))
    .map((entry): PickerRow => ({
      system: entry.system,
      name: entry.name,
      icon: iconOf(entry.system),
      reason: entry.added
        ? ADDED
        : entry.needs_setup && `Needs setup. ${entry.needs_setup}`,
    }))
    .sort((a, b) => Number(a.reason === ADDED) - Number(b.reason === ADDED));
}

export const nothingCalled = (query: string): string =>
  `Nothing called “${query.trim()}” in n8n’s list.`;

export type FieldValue = string | boolean;
export type FieldValues = Readonly<Record<string, FieldValue>>;

/** What a field holds before anyone types. A secret is never prefilled, and a number or a choice starts from n8n's default. */
export function initialValues(fields: readonly FieldOut[]): FieldValues {
  return Object.fromEntries(
    fields.map((field): [string, FieldValue] => {
      if (field.kind === "switch") return [field.name, field.default === true];
      if (field.kind === "secret" || field.default === null)
        return [field.name, ""];
      return [field.name, String(field.default)];
    }),
  );
}

/** What the form starts with, for every way its address may pick. */
export const startOf = (form: SystemFormOut): FieldValues =>
  initialValues([...form.fields, ...form.ways.flatMap((way) => way.fields)]);

/** A field shows while each field it names holds one of its values. */
export function shownFields(
  fields: readonly FieldOut[],
  values: FieldValues,
): readonly FieldOut[] {
  return fields.filter((field) =>
    field.shown_when.every((rule) =>
      rule.values.some(
        (value) => String(value) === String(values[rule.field] ?? ""),
      ),
    ),
  );
}

const isEmpty = (field: FieldOut, values: FieldValues) =>
  field.kind !== "switch" && String(values[field.name] ?? "").trim() === "";

export function firstMissing(
  fields: readonly FieldOut[],
  values: FieldValues,
): FieldOut | undefined {
  return shownFields(fields, values).find(
    (field) => field.required && isEmpty(field, values),
  );
}

const hostOf = (typed: string) =>
  typed
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//, "");

/**
 * The ways the typed address connects, the simpler one first, or none while it could still become another way's, as "codesparks.atl" could. An address whose
 * first name ended in a port or a path is whole, so a host with no dot picks a way too.
 */
export function waysOf(
  form: SystemFormOut,
  values: FieldValues,
): readonly WayOut[] {
  const typed = hostOf(String(values[form.fields[0]?.name ?? ""] ?? ""));
  const host = typed.replace(/[:/].*$/, "").replace(/\.$/, "");
  if (host === "") return [];
  const named = form.ways.filter(
    (way) =>
      way.at !== null && (host === way.at || host.endsWith(`.${way.at}`)),
  );
  if (named.length > 0) return named;
  const dot = host.indexOf(".");
  const rest = dot < 0 ? "" : host.slice(dot + 1);
  const whole = /[:/]/.test(typed);
  if (
    !whole &&
    (typed.endsWith(".") || form.ways.some((way) => way.at?.startsWith(rest)))
  )
    return [];
  return form.ways.filter((way) => way.at === null);
}

/** The way that asks for a key. Signing in asks for nothing here. */
export const wayOf = (
  form: SystemFormOut,
  values: FieldValues,
): WayOut | null =>
  waysOf(form, values).find((way) => way.signs_in === null) ?? null;

/** Every field the form asks now. A form with ways asks only for the address until that picks one. */
export const askedFields = (
  form: SystemFormOut,
  values: FieldValues,
): readonly FieldOut[] => [
  ...form.fields,
  ...(wayOf(form, values)?.fields ?? []),
];

/** The field to fill in next. An address that picks no way yet is still to fill in. */
export function nextMissing(
  form: SystemFormOut,
  values: FieldValues,
): FieldOut | undefined {
  const missing = firstMissing(askedFields(form, values), values);
  return (
    missing ??
    (form.ways.length > 0 && wayOf(form, values) === null
      ? form.fields[0]
      : undefined)
  );
}

/** Where the key works, by the name the form gave it. An address is a site. */
export const wherePointed = (
  form: Pick<SystemFormOut, "fields">,
  at: string | null,
): string => {
  const label = form.fields[0]?.label;
  return `${label === undefined || label === "Web address" ? "Site" : label}: ${at ?? ""}`;
};

export const whereWords = (name: string): string => `Where is your ${name}?`;

/** Why a system that only our Read block calls has nothing under Changes (ADR 0078). */
export const ONLY_READS_WORDS = "None. Our Read block only reads.";

export const fillInWords = (field: FieldOut): string =>
  `Fill in ${field.label} first`;

/** A form of our own is the platform's word, never n8n's (ADR 0078). */
export function needsWords(
  name: string,
  count: number,
  oursOnly: boolean,
): string {
  if (count === 0) return `${name} needs nothing filled in.`;
  return `${oursOnly ? "" : "n8n says "}${name} needs ${count === 1 ? "one thing" : `${String(count)} things`}.`;
}

/** What is sent: the fields shown, a number as a number, a switch as a yes or no, and an empty optional field left out. */
export function payloadOf(
  fields: readonly FieldOut[],
  values: FieldValues,
): Record<string, string | number | boolean> {
  const sent: Record<string, string | number | boolean> = {};
  for (const field of shownFields(fields, values)) {
    const value = values[field.name];
    if (field.kind === "switch") sent[field.name] = value === true;
    else if (typeof value === "string" && value.trim() !== "")
      sent[field.name] = field.kind === "number" ? Number(value) : value;
  }
  return sent;
}

export const removeAskWords = (name: string): string => `Remove ${name}’s key?`;
export const removeYesWords = (name: string): string => `Remove ${name}’s key`;
export const removedWords = (name: string): string =>
  `${name}’s key is removed.`;
export const KEY_IN_SETTINGS_WORDS =
  "Its key is set in the platform’s settings, so it can’t be removed here.";

export const askingWords = (name: string): string => `Asking ${name}…`;
export const answeredWords = (name: string): string =>
  `${name} answered. It is Working.`;

/** What a save said, in the platform's own plain words. A refusal and a try-again both carry their reason. */
export function saveFailWords(
  error: unknown,
  fallback: (error: unknown) => string,
): string {
  return error instanceof ApiError &&
    [403, 409, 422, 503].includes(error.status)
    ? error.message
    : fallback(error);
}

export type Standing = "new" | "working" | "not_working" | "not_tested";

export const standingOf = (system: SystemOut | undefined): Standing =>
  system ? system.state : "new";

/** The line after Done. It never says Working for a system nothing could test. */
export function doneWords(
  name: string,
  before: Standing,
  test: "passed" | "not_available",
): string {
  const state = test === "passed" ? "It is Working." : "It is Not tested.";
  if (before === "new") return `${name} is added. ${state}`;
  if (test === "passed" && before === "not_working")
    return `${name} is working again.`;
  return test === "passed"
    ? `${name} is updated.`
    : `${name} is updated. ${state}`;
}

export function checkedWords(found: SystemOut): string {
  if (found.state === "working")
    return `Checked just now. ${found.name} answered.`;
  if (found.state === "not_tested")
    return `${found.name} has no test now, so it is Not tested.`;
  return `Checked just now. ${found.state_words ?? `${found.name} is not working.`}`;
}

export const formFieldCount = (
  form: SystemFormOut,
  values: FieldValues,
): number => shownFields(form.fields, values).length;
