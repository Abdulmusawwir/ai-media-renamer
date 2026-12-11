import type { ButtonHTMLAttributes } from "react";
import type { LucideIcon } from "lucide-react";

export type SmallButtonVariant = "primary" | "secondary" | "danger";

export interface SmallButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: SmallButtonVariant;
  icon?: LucideIcon;
}

/**
 * Compact shared button: the `.ui-btn` styles at the dense 4px 10px size.
 * The optional icon renders at 14px before the label; every other prop is
 * forwarded to the native button.
 */
export function SmallButton({
  variant = "secondary",
  icon: Icon,
  children,
  className,
  style,
  ...props
}: SmallButtonProps) {
  return (
    <button
      className={className ? `ui-btn ui-btn-${variant} ${className}` : `ui-btn ui-btn-${variant}`}
      style={{ padding: "4px 10px", ...style }}
      {...props}
    >
      {Icon && <Icon size={14} />}
      {children}
    </button>
  );
}
