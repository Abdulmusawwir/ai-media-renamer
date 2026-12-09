import {
  cloneElement,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactElement,
} from "react";

/** After any tooltip has shown, nearby tooltips skip the open delay for a
 *  short grace window — sweeping across a toolbar shouldn't wait 120ms
 *  per icon (DESIGN.md rule 5). Module-level so it works across instances. */
let skipDelayUntil = 0;
const SKIP_DELAY_GRACE_MS = 700;

interface TooltipProps {
  label: string;
  children: ReactElement;
  side?: "top" | "bottom" | "left" | "right";
  delay?: number;
}

/** Accessible tooltip for icon-only and otherwise unexplained controls. */
export function Tooltip({ label, children, side = "top", delay = 120 }: TooltipProps) {
  const id = useId();
  const [visible, setVisible] = useState(false);
  const timer = useRef<number | null>(null);

  const clearTimer = useCallback(() => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  useEffect(() => clearTimer, [clearTimer]);

  const show = () => {
    clearTimer();
    const wait = Date.now() < skipDelayUntil ? 0 : delay;
    timer.current = window.setTimeout(() => setVisible(true), wait);
  };
  const hide = () => {
    clearTimer();
    setVisible(false);
    skipDelayUntil = Date.now() + SKIP_DELAY_GRACE_MS;
  };

  const original = children.props as Record<string, unknown>;
  const callOriginal = (key: string, event: unknown) => {
    const handler = original[key];
    if (typeof handler === "function") {
      (handler as (value: unknown) => void)(event);
    }
  };

  // React 19 types make cloneElement's extra props partial of the child's
  // own props; cast so the injected aria/event props are accepted.
  const child = cloneElement(children as ReactElement<Record<string, unknown>>, {
    "aria-describedby": visible ? id : undefined,
    onMouseEnter: (event: unknown) => {
      show();
      callOriginal("onMouseEnter", event);
    },
    onMouseLeave: (event: unknown) => {
      hide();
      callOriginal("onMouseLeave", event);
    },
    onFocus: (event: unknown) => {
      show();
      callOriginal("onFocus", event);
    },
    onBlur: (event: unknown) => {
      hide();
      callOriginal("onBlur", event);
    },
  });

  return (
    <span className="ui-tooltip-wrap">
      {child}
      {visible && (
        <span role="tooltip" id={id} className={`ui-tooltip ui-tooltip-${side}`}>
          {label}
        </span>
      )}
    </span>
  );
}
