import { Box, Text, Group, UnstyledButton } from "@mantine/core";

const LINK_LINE_RE = /^(https?:\/\/\S+)$/;

/** The backend appends the source link as its own trailing line after the
 * caption body. Splitting it out lets the preview hide it until expanded,
 * matching how LinkedIn itself only shows the link/hashtags past the fold. */
export function splitCaptionAndLink(caption: string): { body: string; link: string | null } {
  const lines = caption.split("\n");
  const lastNonEmpty = [...lines].reverse().find((l) => l.trim() !== "");
  if (lastNonEmpty && LINK_LINE_RE.test(lastNonEmpty.trim())) {
    const idx = lines.lastIndexOf(lastNonEmpty);
    const body = lines.slice(0, idx).join("\n").replace(/\n+$/, "");
    return { body, link: lastNonEmpty.trim() };
  }
  return { body: caption, link: null };
}

const SENTENCE_SPLIT_RE = /(?<=[.!?])\s+/;

/** Compare mode doesn't diff text (these versions are meant to differ, not
 * drift apart accidentally) - it highlights the two spots that actually
 * carry the angle: the opening hook and the closing call to action. */
function renderWithHighlightedEnds(text: string) {
  const sentences = text.split(SENTENCE_SPLIT_RE).filter((s) => s.trim());
  if (sentences.length < 2) return text;
  const [first, ...rest] = sentences;
  const last = rest.pop() ?? "";
  return (
    <>
      <Text
        component="span"
        fw={700}
        style={{ textDecoration: "underline", textDecorationColor: "var(--mantine-color-violet-5)" }}
      >
        {first}
      </Text>{" "}
      {rest.join(" ")}{" "}
      <Text component="span" fs="italic" fw={700} c="violet">
        {last}
      </Text>
    </>
  );
}

/** Mirrors the backend's check_hook_fold: does the opening sentence end
 * within `foldChars`? Computed client-side so the desktop/mobile toggle
 * updates the indicator live, without a round trip. */
export function hookFits(body: string, foldChars: number): boolean {
  const match = body.match(/^.*?[.!?](?=\s|$)/);
  if (!match) return false;
  return match[0].length <= foldChars;
}

interface Props {
  body: string;
  link: string | null;
  hashtags: string[];
  imageText: string;
  imageSrc?: string | null;
  foldChars: number;
  expanded: boolean;
  compareMode?: boolean;
  onToggleExpand: () => void;
  onImageClick?: () => void;
}

export default function LinkedInPostPreview({
  body,
  link,
  hashtags,
  imageText,
  imageSrc,
  foldChars,
  expanded,
  compareMode = false,
  onToggleExpand,
  onImageClick,
}: Props) {
  const isTruncated = body.length > foldChars;
  const visibleText = expanded || !isTruncated ? body : body.slice(0, foldChars);

  return (
    <Box>
      <Group gap={8} mb={8}>
        <Box
          w={32}
          h={32}
          style={{
            borderRadius: "50%",
            background: "var(--mantine-color-violet-6)",
            color: "white",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            fontWeight: 700,
            fontSize: 14,
            flexShrink: 0,
          }}
        >
          D
        </Box>
        <Box>
          <Text size="xs" fw={700}>
            Dynatech Consultancy
          </Text>
          <Text size="xs" fw={500}>
            Company Page · Now
          </Text>
        </Box>
      </Group>

      <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>
        {expanded && compareMode ? renderWithHighlightedEnds(visibleText) : visibleText}
        {!expanded && isTruncated && "..."}
        {!expanded && isTruncated && (
          <UnstyledButton
            component="span"
            onClick={onToggleExpand}
            style={{ color: "var(--mantine-color-blue-6)", fontWeight: 600, marginLeft: 4 }}
          >
            see more
          </UnstyledButton>
        )}
      </Text>

      {expanded && (
        <>
          {link && (
            <Text size="sm" c="blue" mt={6} style={{ wordBreak: "break-all" }}>
              {link}
            </Text>
          )}
          <Group gap={4} mt={8} wrap="wrap">
            {hashtags.map((tag) => (
              <Text key={tag} size="xs" c="blue" fw={500}>
                {tag}
              </Text>
            ))}
          </Group>
          <UnstyledButton
            onClick={onToggleExpand}
            style={{ color: "var(--mantine-color-dimmed)", fontSize: 12, fontWeight: 600, marginTop: 4 }}
          >
            see less
          </UnstyledButton>
        </>
      )}

      {imageSrc ? (
        <>
          <Box
            mt="sm"
            h={220}
            style={{
              borderRadius: 8,
              overflow: "hidden",
              backgroundColor: "var(--mantine-color-dark-6)",
              cursor: "zoom-in",
            }}
            onClick={onImageClick}
            role="button"
            tabIndex={0}
            aria-label="View full image"
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onImageClick?.();
              }
            }}
          >
            <img
              src={imageSrc}
              alt={imageText}
              style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
            />
          </Box>
          <UnstyledButton
            onClick={onImageClick}
            style={{ color: "var(--mantine-color-blue-6)", fontSize: 12, fontWeight: 600, marginTop: 4 }}
          >
            View full image
          </UnstyledButton>
        </>
      ) : (
        <>
          <Box
            mt="sm"
            h={110}
            style={{
              borderRadius: 8,
              background: "linear-gradient(135deg, var(--mantine-color-violet-7), var(--mantine-color-grape-6))",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              padding: 12,
            }}
          >
            <Text ta="center" fw={700} c="white" size="sm">
              {imageText}
            </Text>
          </Box>
          <Text size="xs" fw={500} mt={4}>
            Placeholder only - no image generated yet
          </Text>
        </>
      )}
    </Box>
  );
}
