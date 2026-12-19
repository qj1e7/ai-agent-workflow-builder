import type { ReactNode } from "react";
import { cx } from "./cx";
import styles from "./Tabs.module.css";

interface TabsProps<T extends string> {
  /** What the tabs switch between, read out by a screen reader. */
  readonly label: string;
  readonly tabs: readonly { readonly value: T; readonly label: ReactNode }[];
  readonly value: T;
  readonly onChange: (value: T) => void;
  readonly className?: string;
}

/** Direction B's tabs: buttons over a line, the chosen one blue and underlined. Each button says `aria-pressed`. */
export function Tabs<T extends string>({
  label,
  tabs,
  value,
  onChange,
  className,
}: TabsProps<T>) {
  return (
    <div
      className={cx(styles["tabs"], className)}
      role="group"
      aria-label={label}
    >
      {tabs.map((tab) => (
        <button
          key={tab.value}
          type="button"
          data-tab={tab.value}
          aria-pressed={tab.value === value}
          onClick={() => onChange(tab.value)}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}
