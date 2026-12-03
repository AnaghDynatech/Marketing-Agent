import { useClipboard } from "@mantine/hooks";
import { IconCheck, IconCopy } from "@tabler/icons-react";
import { IconButton } from "./IconButton";

// Copies a caption; the icon turns into a check and the label says "Copied" for 1.5s.
export function CopyCaptionButton({ value, label = "Copy caption" }: { value: string; label?: string }) {
  const clipboard = useClipboard({ timeout: 1500 });
  return (
    <IconButton
      label={clipboard.copied ? "Copied" : label}
      data-copied={clipboard.copied || undefined}
      className="ui-copy-btn"
      onClick={() => clipboard.copy(value)}
    >
      {clipboard.copied ? (
        <IconCheck size={18} stroke={1.75} aria-hidden="true" />
      ) : (
        <IconCopy size={18} stroke={1.75} aria-hidden="true" />
      )}
    </IconButton>
  );
}
