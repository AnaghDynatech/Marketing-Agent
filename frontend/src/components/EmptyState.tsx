import { Stack, ThemeIcon, Text, Button } from "@mantine/core";
import type { Icon as TablerIconType } from "@tabler/icons-react";

/**
 * Shared empty-state panel (skill's EmptyPanel): icon tile, title, one
 * sentence of *why*, and an optional single action - only rendered when
 * that action already exists on the page (per the approved plan, this
 * never adds a new capability, just a consistent empty-state look).
 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  actionLabel,
  onAction,
}: {
  icon: TablerIconType;
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  return (
    <Stack align="center" gap={8} py={40}>
      <ThemeIcon
        size={48}
        radius="xl"
        variant="light"
        styles={{
          root: {
            backgroundColor: "var(--surface-subtle)",
            border: "1px solid var(--border-default)",
            color: "var(--text-tertiary)",
          },
        }}
      >
        <Icon size={22} />
      </ThemeIcon>
      <Text fw={600} size="sm">
        {title}
      </Text>
      <Text size="xs" c="dimmed" maw={360} ta="center">
        {description}
      </Text>
      {actionLabel && onAction ? (
        <Button size="sm" variant="light" onClick={onAction} mt={4}>
          {actionLabel}
        </Button>
      ) : null}
    </Stack>
  );
}
