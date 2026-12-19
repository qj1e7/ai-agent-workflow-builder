import type { HTMLAttributes } from "react";
import { cx } from "./cx";
import styles from "./Note.module.css";

export type NoteTone = "soft" | "ok" | "warn" | "bad" | "info";

interface NoteProps extends HTMLAttributes<HTMLDivElement> {
  /** Grey by default. */
  readonly tone?: NoteTone;
}

/** Direction B's note: what the page wants the person to read, in a tinted box. Put an icon first for a state. */
export function Note({
  tone = "soft",
  className,
  children,
  ...rest
}: NoteProps) {
  return (
    <div
      {...rest}
      className={cx(styles["note"], tone !== "soft" && styles[tone], className)}
    >
      {children}
    </div>
  );
}
