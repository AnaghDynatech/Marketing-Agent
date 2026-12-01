import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Box, Group, Title, Text, Button, Stack, Tabs, Modal } from "@mantine/core";
import { IconX, IconWand, IconStack2 } from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import type { ImageLayer } from "../api";
import ImageInpaintEditor from "../components/ImageInpaintEditor";
import LayerEditor from "../components/LayerEditor";

interface PendingResult {
  imageLink: string;
  imageUrl: string;
  backgroundImageLink?: string;
  layers?: ImageLayer[];
}

// A dedicated browser window/tab (opened via window.open from
// EditVersionModal, never a route the sidebar links to) so the canvas gets
// real screen space and room to grow further tools, instead of being
// cramped into a modal. "Use this image" asks for a yes/no confirmation
// here, then - on yes - saves the result as a new version directly (no
// extra trip back to the Edit dialog), tells the opener via postMessage to
// refresh and close itself, then closes itself.
export default function CanvasEditPage() {
  const { token } = useAuth();
  const [params] = useSearchParams();
  const [pendingResult, setPendingResult] = useState<PendingResult | null>(null);
  const [saving, setSaving] = useState(false);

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

  // "Use this image" only opens the yes/no confirmation - nothing is saved
  // until the user confirms.
  function postAIResult(imageLink: string, imageUrl: string) {
    setPendingResult({ imageLink, imageUrl });
  }

  // Layers result: same background, new positions - stays layer-editable.
  function postLayersResult(imageLink: string, imageUrl: string, newLayers: ImageLayer[]) {
    setPendingResult({ imageLink, imageUrl, backgroundImageLink, layers: newLayers });
  }

  function cancelSave() {
    setPendingResult(null);
  }

  async function confirmSave() {
    if (!pendingResult || !token || !platform) return;
    setSaving(true);
    try {
      await api.editVersionManual(
        token,
        postId,
        platform,
        Number(versionNumber),
        {},
        false,
        {
          imageLink: pendingResult.imageLink,
          backgroundImageLink: pendingResult.backgroundImageLink ?? null,
          layers: pendingResult.layers ?? null,
        },
      );
      window.opener?.postMessage({ type: "image-canvas-version-saved", postId, platform }, window.location.origin);
      window.opener?.focus();
      window.close();
    } catch (err) {
      setSaving(false);
      notifications.show({
        title: "Could not save this as a new version",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    }
  }

  return (
    <Box h="100vh" style={{ display: "flex", flexDirection: "column" }}>
      <Group justify="space-between" px="lg" py="sm" style={{ borderBottom: "1px solid var(--border-default)" }}>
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

      <Modal opened={!!pendingResult} onClose={cancelSave} title="Save as a new version?" centered>
        <Text size="sm" mb="lg">
          Do you want to save this edited image as a new version? Version {versionNumber} stays exactly
          as it is either way.
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={cancelSave} disabled={saving}>
            No
          </Button>
          <Button onClick={confirmSave} loading={saving}>
            Yes, save as new version
          </Button>
        </Group>
      </Modal>
    </Box>
  );
}
