import type { HTMLAttributes } from "react";
import { cx } from "./cx";
import styles from "./Tile.module.css";

export type TileTone =
  "blue" | "github" | "verify" | "jira" | "wait" | "stop" | "done";

interface TileProps extends HTMLAttributes<HTMLSpanElement> {
  /** Blue by default. */
  readonly tone?: TileTone;
  readonly small?: boolean;
}

/** The icon tile at the left of a list row. It holds one icon, and is hidden from a screen reader, so the row's words name the row. */
export function Tile({
  tone = "blue",
  small = false,
  className,
  children,
  ...rest
}: TileProps) {
  return (
    <span
      aria-hidden="true"
      {...rest}
      className={cx(
        styles["tile"],
        tone !== "blue" && styles[tone],
        small && styles["small"],
        className,
      )}
    >
      {children}
    </span>
  );
}
