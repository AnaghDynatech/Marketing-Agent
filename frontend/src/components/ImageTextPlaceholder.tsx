import { Box, Text } from "@mantine/core";

/**
 * Shared "no image generated yet" mockup: a brand-gradient tile with the
 * post's image text centered on it. Was duplicated almost verbatim between
 * LinkedInPostPreview and Approved - one definition here instead.
 */
export function ImageTextPlaceholder({
  imageText,
  height,
  radius,
  mt,
}: {
  imageText: string;
  height: number;
  radius?: number;
  mt?: string;
}) {
  return (
    <Box
      h={height}
      mt={mt}
      style={{
        borderRadius: radius,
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
  );
}
