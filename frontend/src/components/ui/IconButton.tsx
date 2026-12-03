import { forwardRef, type ComponentPropsWithoutRef, type ReactNode } from "react";
import { ActionIcon, Tooltip } from "@mantine/core";

type Props = Omit<ComponentPropsWithoutRef<"button">, "color" | "children"> & {
  /** Required: becomes aria-label and the tooltip. */
  label: string;
  children: ReactNode;
  /** Hide the tooltip (e.g. when a menu opens from the button). */
  noTooltip?: boolean;
  /** Destructive action (delete): red icon, red tint on hover. */
  danger?: boolean;
  /** Shows a spinner and blocks clicks while an action runs. */
  loading?: boolean;
};

// Icon-only button: ghost look, 36px, radius 10, always labelled.
export const IconButton = forwardRef<HTMLButtonElement, Props>(function IconButton(
  { label, children, className, noTooltip, danger, ...rest },
  ref,
) {
  const button = (
    <ActionIcon
      ref={ref}
      variant="subtle"
      size="md"
      radius="md"
      aria-label={label}
      data-danger={danger || undefined}
      className={className ? `ui-icon-button ${className}` : "ui-icon-button"}
      {...rest}
    >
      {children}
    </ActionIcon>
  );
  if (noTooltip) return button;
  return (
    <Tooltip label={label} openDelay={400} withinPortal>
      {button}
    </Tooltip>
  );
});
