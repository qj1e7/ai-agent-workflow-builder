import { Fragment, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { useCheckSystem, useSystems } from "../../api/capabilityQueries";
import { useErrorWords } from "../../api/context";
import { useLatch } from "../../api/latch";
import type { ApprovedChangesOut, SystemId, SystemOut } from "../../api/types";
import { Button } from "../../ui/Button";
import { Pill, type PillTone } from "../../ui/Pill";
import { AlertMark, SystemMark } from "./marks";
import {
  addedLine,
  APPROVED_CHANGES_WORDS,
  changesElsewhereWords,
  checkedWords,
  CHECK_READS_WORDS,
  doneWords,
  healthWords,
  ADDED,
  GITHUB_WITH_NO_KEY,
  iconOf,
  nothingCalled,
  NOTHING_YET,
  ONLY_READS_WORDS,
  OPERATORS_WORDS,
  PICK_WORDS,
  pickerRows,
  READ_ONLY_WORDS,
  removedWords,
  saveFailWords,
  SET_IN_SETTINGS_WORDS,
  STATE_HEALTH,
  STATE_WORD,
  standingOf,
  STOP_ANYTIME_WORDS,
  tokenEndWords,
  whereLine,
  type Health,
} from "./systems";
import { WithRemoveKey } from "./RemoveKey";
import { Notes } from "./SystemField";
import { type SavedSystem, SystemForm } from "./SystemForm";
import { TeamsPosts } from "./TeamsPosts";
import styles from "./Settings.module.css";
import own from "./SystemForm.module.css";

const TONE: Record<Health, PillTone> = { ok: "ok", warn: "bad", off: "off" };
const DOT: Record<Health, string> = { ok: "ok", warn: "wait", off: "off" };

function CheckNow({ system }: { system: SystemOut }) {
  const check = useCheckSystem(system.system);
  const latch = useLatch();
  const words = useErrorWords();
  const press = () =>
    latch.run((settled) => check.mutate(undefined, { onSettled: settled }));
  return (
    <>
      <Button small loading={check.isPending} onClick={press}>
        Check now
        <span className="visually-hidden"> for {system.name}</span>
      </Button>
      {check.isError ? (
        <p className={styles["error"]} role="alert">
          <AlertMark />
          <span>Could not check. {saveFailWords(check.error, words)}</span>
        </p>
      ) : check.isSuccess ? (
        <p className={styles["small"]} role="status">
          {checkedWords(check.data)}
        </p>
      ) : null}
    </>
  );
}

function Can({
  title,
  items,
  name,
  none = NOTHING_YET,
}: {
  title: string;
  items: readonly string[];
  name: string;
  none?: string;
}) {
  return (
    <div>
      <dt>{title}</dt>
      <dd>
        {items.length > 0 ? (
          <ul aria-label={`${title} ${name}`}>
            {items.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        ) : (
          <span className={styles["small"]}>{none}</span>
        )}
      </dd>
    </div>
  );
}

/** Where our Make the approved changes block writes. The platform's settings hold it, so it has no state, no form and no buttons. */
function ApprovedChangesCard({ approved }: { approved: ApprovedChangesOut }) {
  const where = whereLine(approved);
  return (
    <article
      className={styles["connection"]}
      data-system="approved_changes"
      aria-label={approved.name}
    >
      <div className={styles["connectionTop"]}>
        <span className={styles["sys"]} aria-hidden="true">
          <SystemMark kind={iconOf(approved.system)} />
        </span>
        <div className={styles["connectionName"]}>
          <h3>{approved.name}</h3>
          {where ? <p className={styles["when"]}>{where}</p> : null}
          <p className={styles["when"]}>{SET_IN_SETTINGS_WORDS}</p>
        </div>
      </div>
      <p className={styles["small"]}>{APPROVED_CHANGES_WORDS}</p>
      <dl
        className={styles["facts"]}
        aria-label={`What approved changes can do with ${approved.name}`}
      >
        <Can title="Changes" items={approved.changes} name={approved.name} />
      </dl>
    </article>
  );
}

interface CardProps {
  readonly system: SystemOut;
  /** The approved changes account beside this system, whose card lists what is changed there. */
  readonly approved?: ApprovedChangesOut | null;
  readonly canChange: boolean;
  readonly now: Date;
  readonly open: boolean;
  readonly onOpen: () => void;
  readonly onClose: () => void;
  readonly onDone: (saved: SavedSystem) => void;
  /** Only Settings, Systems offers to remove a key. */
  readonly onRemoved?: () => void;
  /** The page keeps one primary button, so only the first broken system's Fix is one, and only while no form is open. */
  readonly primaryFix?: boolean;
}

export function SystemCard({
  system,
  approved = null,
  canChange,
  now,
  open,
  onOpen,
  onClose,
  onDone,
  onRemoved,
  primaryFix = true,
}: CardProps) {
  const where = whereLine(system);
  const broken = system.state === "not_working";
  const end = tokenEndWords(system, now);
  const buttons = canChange ? (
    <>
      <CheckNow system={system} />
      {open ? null : (
        <Button
          small
          variant={broken && primaryFix ? "primary" : "secondary"}
          onClick={onOpen}
        >
          {broken ? `Fix ${system.name}` : `Update ${system.name}`}
        </Button>
      )}
    </>
  ) : null;
  return (
    <article
      className={styles["connection"]}
      data-system={system.system}
      data-state={system.state}
      aria-label={system.name}
    >
      <div className={styles["connectionTop"]}>
        <span className={styles["sys"]} aria-hidden="true">
          <SystemMark kind={iconOf(system.system)} />
        </span>
        <div className={styles["connectionName"]}>
          <h3>{system.name}</h3>
          {where ? <p className={styles["when"]}>{where}</p> : null}
          <p className={styles["when"]}>{addedLine(system, now)}</p>
        </div>
        <span className={styles["tags"]}>
          <Pill tone={TONE[STATE_HEALTH[system.state]]}>
            {STATE_WORD[system.state]}
          </Pill>
        </span>
      </div>
      {broken && system.state_words ? (
        <p className={styles["callout"]}>
          <AlertMark />
          <span>{system.state_words}</span>
        </p>
      ) : null}
      {system.state === "working" && system.state_words ? (
        <p className={styles["small"]}>{system.state_words}</p>
      ) : null}
      {end && system.state === "working" && system.key_ends_soon ? (
        <p className={styles["callout"]}>
          <AlertMark />
          <span>{end}</span>
        </p>
      ) : end ? (
        <p className={styles["small"]}>{end}</p>
      ) : null}
      <dl
        className={styles["facts"]}
        aria-label={`What workflows can do with ${system.name}`}
      >
        <Can title="Reads" items={system.reads} name={system.name} />
        <Can
          title="Changes"
          items={system.changes}
          name={system.name}
          none={
            approved
              ? changesElsewhereWords(approved.name)
              : system.ours_only
                ? ONLY_READS_WORDS
                : NOTHING_YET
          }
        />
      </dl>
      <Notes lines={system.notes} />
      {open ? (
        <SystemForm
          system={system.system}
          onDone={onDone}
          onCancel={onClose}
          withNotes={false}
        />
      ) : null}
      {canChange && onRemoved && !open ? (
        <WithRemoveKey system={system} onRemoved={onRemoved}>
          {buttons}
        </WithRemoveKey>
      ) : (
        <div className={styles["buttons"]}>{buttons}</div>
      )}
    </article>
  );
}

interface AddProps {
  readonly offered: Parameters<typeof pickerRows>[0];
  readonly onDone: (saved: SavedSystem) => void;
  readonly onCancel: () => void;
}

/** Pick a system from n8n's list, then the one form. Added ones and ones n8n can't take yet are listed, but can't be picked. */
function AddSystem({ offered, onDone, onCancel }: AddProps) {
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<SystemId | null>(null);
  if (picked)
    return (
      <SystemForm
        system={picked}
        onDone={onDone}
        onCancel={onCancel}
        onBack={() => setPicked(null)}
      />
    );
  const rows = pickerRows(offered, query);
  const notYet = rows.filter(
    (row) => row.reason !== null && row.reason !== ADDED,
  );
  return (
    <div className={own["form"]} role="group" aria-label="Add a system">
      <div className={own["picker"]}>
        <label htmlFor="systems-find">
          <b>Add a system</b>
        </label>
        <span className={styles["small"]}>{PICK_WORDS}</span>
        <input
          id="systems-find"
          type="search"
          className={styles["input"]}
          autoComplete="off"
          spellCheck={false}
          placeholder="Find a system"
          aria-label="Find a system"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <ul className={own["list"]} aria-label="Systems n8n can connect to">
          {rows
            .filter((row) => row.reason === null || row.reason === ADDED)
            .map((row) => (
              <li key={row.system}>
                {row.reason === null ? (
                  <button
                    type="button"
                    className={own["opt"]}
                    onClick={() => setPicked(row.system)}
                  >
                    <span className={own["icon"]} aria-hidden="true">
                      <SystemMark kind={row.icon} />
                    </span>
                    <span>{row.name}</span>
                  </button>
                ) : (
                  <div className={own["opt"]} data-quiet="">
                    <span className={own["icon"]} aria-hidden="true">
                      <SystemMark kind={row.icon} />
                    </span>
                    <span className={own["optText"]}>
                      <span>{row.name}</span>
                      <small>{row.reason}</small>
                    </span>
                  </div>
                )}
              </li>
            ))}
        </ul>
        {notYet.length > 0 ? (
          <ul
            className={own["notYet"]}
            aria-label="Systems that can’t be added yet"
          >
            {notYet.map((row) => (
              <li key={row.system}>
                {row.name}: {row.reason}
              </li>
            ))}
          </ul>
        ) : null}
        {rows.length === 0 ? (
          <p className={styles["small"]} role="status">
            {nothingCalled(query)}
          </p>
        ) : null}
        <div className={own["foot"]}>
          <span>{STOP_ANYTIME_WORDS}</span>
          <Button small onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </div>
    </div>
  );
}

export function SystemsTab({ now }: { now: Date }) {
  const systems = useSystems();
  const words = useErrorWords();
  const [params] = useSearchParams();
  const [adding, setAdding] = useState<boolean | null>(null);
  const [fixing, setFixing] = useState<SystemId | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [teamsFormOpen, setTeamsFormOpen] = useState(false);
  const said = useRef<HTMLParagraphElement>(null);
  const cardGone = useRef(false);
  useEffect(() => {
    if (!cardGone.current) return;
    cardGone.current = false;
    said.current?.focus();
  }, [notice]);
  if (systems.isPending) {
    return (
      <p className="muted" role="status">
        Loading
      </p>
    );
  }
  if (systems.isError) {
    return (
      <section className={styles["panel"]} aria-labelledby="systems-heading">
        <h2 id="systems-heading" className="visually-hidden">
          Systems
        </h2>
        <p role="alert">
          Systems are not available right now. {words(systems.error)}
        </p>
        <div className={styles["buttons"]}>
          <Button onClick={() => void systems.refetch()}>Try again</Button>
        </div>
      </section>
    );
  }
  const {
    added,
    offered,
    you_can_change: canChange,
    approved_changes: approved,
    certificate_warnings: ending,
  } = systems.data;
  const besideAdded =
    approved !== null &&
    added.some((system) => system.system === approved.system);
  const showAdd = canChange && (adding ?? params.get("add") === "1");
  const firstBroken = added.find(
    (system) => system.state === "not_working",
  )?.system;
  const finished = (before: SystemOut | undefined) => (saved: SavedSystem) => {
    setNotice(doneWords(saved.system.name, standingOf(before), saved.test));
    setAdding(false);
    setFixing(null);
  };
  return (
    <section
      className={`${styles["panel"]} ${styles["connectionsPanel"]}`}
      aria-labelledby="systems-heading"
    >
      <h2 id="systems-heading" className="visually-hidden">
        Systems
      </h2>
      <div className={styles["health"]}>
        <span className={styles["hdots"]} aria-hidden="true">
          {added.map((system) => (
            <i
              key={system.system}
              data-tone={DOT[STATE_HEALTH[system.state]]}
            />
          ))}
        </span>
        <span>
          <b>{healthWords(added)}</b> {CHECK_READS_WORDS}
        </span>
        {canChange && !showAdd ? (
          <Button
            small
            onClick={() => setAdding(true)}
            style={{ marginInlineStart: "auto" }}
          >
            Add a system
          </Button>
        ) : null}
      </div>
      <p className={styles["small"]}>
        {canChange ? OPERATORS_WORDS : READ_ONLY_WORDS}
      </p>
      {added.some((system) => system.system === "github") ? null : (
        <p className={styles["small"]}>{GITHUB_WITH_NO_KEY}</p>
      )}
      {ending.map((warning) => (
        <p key={warning} className={styles["callout"]}>
          <AlertMark />
          <span>{warning}</span>
        </p>
      ))}
      {notice ? (
        <p className={styles["found"]} role="status" ref={said} tabIndex={-1}>
          {notice}
        </p>
      ) : null}
      {showAdd ? (
        <AddSystem
          offered={offered}
          onDone={finished(undefined)}
          onCancel={() => setAdding(false)}
        />
      ) : null}
      <div className={styles["connections"]}>
        {added.map((system) => {
          const beside = approved?.system === system.system ? approved : null;
          return (
            <Fragment key={system.system}>
              <SystemCard
                system={system}
                approved={beside}
                canChange={canChange}
                now={now}
                open={fixing === system.system}
                primaryFix={
                  fixing === null &&
                  !showAdd &&
                  !teamsFormOpen &&
                  system.system === firstBroken
                }
                onOpen={() => {
                  setNotice(null);
                  setFixing(system.system);
                }}
                onClose={() => setFixing(null)}
                onDone={finished(system)}
                onRemoved={() => {
                  cardGone.current = true;
                  setNotice(removedWords(system.name));
                }}
              />
              {beside ? <ApprovedChangesCard approved={beside} /> : null}
            </Fragment>
          );
        })}
        {approved && !besideAdded ? (
          <ApprovedChangesCard approved={approved} />
        ) : null}
      </div>
      <TeamsPosts now={now} onFormOpen={setTeamsFormOpen} />
    </section>
  );
}
