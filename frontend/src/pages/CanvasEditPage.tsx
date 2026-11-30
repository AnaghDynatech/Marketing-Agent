import { useSearchParams } from "react-router-dom";
import { Box, Group, Title, Text, Button, Stack, Tabs } from "@mantine/core";
import { IconX, IconWand, IconStack2 } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import type { ImageLayer } from "../api";
import ImageInpaintEditor from "../components/ImageInpaintEditor";
import LayerEditor from "../components/LayerEditor";

// A dedicated browser window/tab (opened via window.open from
// EditVersionModal, never a route the sidebar links to) so the canvas gets
// real screen space and room to grow further tools, instead of being
// cramped into a modal. Talks back to the window that opened it via
// postMessage, then closes itself.
export default function CanvasEditPage() {
  const { token } = useAuth();
  const [params] = useSearchParams();

  const postId = Number(params.get("postId"));
  const imageLink = params.get("imageLink") ?? "";
  const imageUrl = params.get("imageUrl") ?? "";
  const platform = params.get("platform") ?? "";
  const versionNumber = params.get("version") ?? "";
  const backgroundImageLink = params.get("backgroundImageLink") ?? "";
  const layersParam = params.get("layers") ?? "";

  let initialLayers: ImageLayer[] = [];
  try {
    initialLayers = layersParam ? JSON.parse(layersParam) : [];
  } catch {
    initialLayers = [];
  }
  const hasLayers = !!backgroundImageLink && initialLayers.length > 0;

  if (!token || !postId || !imageLink || !imageUrl) {
    return (
      <Stack align="center" justify="center" h="100vh" p="xl">
        <Text c="dimmed">This window needs to be opened from an existing post version's Edit dialog.</Text>
      </Stack>
    );
  }

  function sendResult(extra: { imageLink: string; imageUrl: string; backgroundImageLink?: string; layers?: ImageLayer[] }) {
    window.opener?.postMessage(
      { type: "image-canvas-result", postId, platform, version: versionNumber, ...extra },
      window.location.origin,
    );
    window.close();
  }

  // AI-brush result: a flat picture again, no layer data carried forward.
  function postAIResult(imageLink: string, imageUrl: string) {
    sendResult({ imageLink, imageUrl });
  }

  // Layers result: same background, new positions - stays layer-editable.
  function postLayersResult(imageLink: string, imageUrl: string, newLayers: ImageLayer[]) {
    sendResult({ imageLink, imageUrl, backgroundImageLink, layers: newLayers });
  }

  return (
    <Box h="100vh" style={{ display: "flex", flexDirection: "column" }}>
      <Group justify="space-between" px="lg" py="sm" style={{ borderBottom: "1px solid var(--mantine-color-dark-4)" }}>
        <div>
          <Title order={4}>Edit image</Title>
          <Text size="xs" c="dimmed">
            Post #{postId}
            {platform ? ` · ${platform}` : ""}
            {versionNumber ? ` · version ${versionNumber}` : ""}
          </Text>
        </div>
        <Button variant="subtle" color="gray" leftSection={<IconX size={16} />} onClick={() => window.close()}>
          Close window
        </Button>
      </Group>

      <Tabs defaultValue="ai" style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
        <Tabs.List px="lg">
          <Tabs.Tab value="ai" leftSection={<IconWand size={14} />}>
            AI Edit
          </Tabs.Tab>
          <Tabs.Tab value="layers" leftSection={<IconStack2 size={14} />} disabled={!hasLayers}>
            Layers {!hasLayers && "(unavailable for this image)"}
          </Tabs.Tab>
        </Tabs.List>

        <Tabs.Panel value="ai" style={{ flex: 1, minHeight: 0 }}>
          <ImageInpaintEditor
            token={token}
            postId={postId}
            initialImageUrl={imageUrl.startsWith("http") ? imageUrl : api.imageUrl(imageUrl)}
            initialImageLink={imageLink}
            onApply={postAIResult}
            onClose={() => window.close()}
          />
        </Tabs.Panel>

        <Tabs.Panel value="layers" style={{ flex: 1, minHeight: 0 }}>
          {hasLayers && (
            <LayerEditor
              token={token}
              postId={postId}
              backgroundImageLink={backgroundImageLink}
              backgroundImageUrl={api.imageUrl(`/content/images/${backgroundImageLink}`)}
              initialLayers={initialLayers}
              onApply={postLayersResult}
              onClose={() => window.close()}
            />
          )}
        </Tabs.Panel>
      </Tabs>
    </Box>
  );
}
