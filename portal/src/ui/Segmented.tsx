import { cx } from "./cx";
import styles from "./Segmented.module.css";

interface SegmentedProps<T extends string> {
  /** What the group filters, read out by a screen reader. */
  readonly label: string;
  readonly options: readonly { readonly value: T; readonly label: string }[];
  readonly value: T;
  readonly onChange: (value: T) => void;
  readonly className?: string;
}

/** Direction B's segmented filter: a row of buttons where the pressed one shows the choice. Each button says `aria-pressed`. */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  className,
}: SegmentedProps<T>) {
  return (
    <div
      className={cx(styles["seg"], className)}
      role="group"
      aria-label={label}
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
