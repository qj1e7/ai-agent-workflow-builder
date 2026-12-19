import type { HTMLAttributes } from "react";
import { cx } from "./cx";
import styles from "./Empty.module.css";

/** Direction B's empty state. Put a `<b>` line first for the bold sentence, then the words. */
export function Empty({
  className,
  children,
  ...rest
}: HTMLAttributes<HTMLDivElement>) {
  return (
    <div {...rest} className={cx(styles["empty"], className)}>
      {children}
    </div>
  );
}
