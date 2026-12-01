import { useEffect, useState } from "react";
import { Modal, Tabs, Stack, TextInput, Textarea, TagsInput, Button, Group, Text, Alert, Tooltip } from "@mantine/core";
import { IconEdit, IconWand, IconInfoCircle, IconBrush } from "@tabler/icons-react";
import * as api from "../api";

interface Props {
  opened: boolean;
  onClose: () => void;
  version: api.ContentVersion | null;
  submitting: boolean;
  postId: number;
  platform?: string;
  onManualSubmit: (fields: api.ManualEditFields, regenerateImage: boolean, staged: api.StagedImage | null) => void;
  onAISubmit: (changeRequest: string, regenerateImage: boolean, staged: api.StagedImage | null) => void;
}

export default function EditVersionModal({
  opened,
  onClose,
  version,
  submitting,
  postId,
  platform,
  onManualSubmit,
  onAISubmit,
}: Props) {
  const [tab, setTab] = useState<string | null>("manual");
  const [caption, setCaption] = useState("");
  const [hashtags, setHashtags] = useState<string[]>([]);
  const [imageText, setImageText] = useState("");
  const [postDescription, setPostDescription] = useState("");
  const [changeRequest, setChangeRequest] = useState("");

  useEffect(() => {
    if (version && opened) {
      // Strip the trailing source-link line so the user edits just the body -
      // the link is re-appended by the backend automatically.
      const lines = version.caption.split("\n");
      const last = [...lines].reverse().find((l) => l.trim() !== "");
      const body =
        last && /^https?:\/\/\S+$/.test(last.trim())
          ? lines.slice(0, lines.lastIndexOf(last)).join("\n").replace(/\n+$/, "")
          : version.caption;
      setCaption(body);
      setHashtags(version.hashtags.map((t) => t.replace(/^#/, "")));
      setImageText(version.image_text);
      setPostDescription(version.post_description);
      setChangeRequest("");
      setTab("manual");
    }
  }, [version, opened]);

  if (!version) return null;

  const canOpenCanvas = !!version.image_url;

  // The canvas editor runs in its own browser window (opened via
  // window.open below), not a modal-on-modal - it directly saves a new
  // version itself once the user confirms there, then tells
  // ContentPostDetail (via postMessage, handled there) to refresh and
  // close this dialog. Nothing is staged through this modal any more.
  function openCanvasWindow() {
    if (!version?.image_url) return;
    const link = version.image_url.replace(/^\/content\/images\//, "");
    const url = api.imageUrl(version.image_url);
    const params = new URLSearchParams({
      postId: String(postId),
      imageLink: link,
      imageUrl: url,
      version: String(version.version_number),
    });
    if (platform) params.set("platform", platform);

    if (version.background_image_link && version.image_layers && version.image_layers.length > 0) {
      params.set("backgroundImageLink", version.background_image_link);
      params.set("layers", JSON.stringify(version.image_layers));
    }

    const win = window.open(
      `/canvas-edit?${params.toString()}`,
      `canvas-edit-${postId}-${version.version_number}`,
      "width=1400,height=900",
    );
    win?.focus();
  }

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={<Text fw={700}>Edit version {version.version_number}</Text>}
      size="lg"
      centered
      overlayProps={{ backgroundOpacity: 0.55, blur: 6 }}
    >
      <Text size="sm" mb="md">
        This always creates a <strong>new version</strong> - version {version.version_number} stays
        exactly as it is. It runs in the background, so feel free to close this and keep working.
      </Text>

      <Tooltip label="This version has no image yet" disabled={canOpenCanvas}>
        <Button
          variant="light"
          color="violet"
          leftSection={<IconBrush size={16} />}
          onClick={openCanvasWindow}
          disabled={!canOpenCanvas}
          w="fit-content"
          mb="md"
        >
          Open in Canvas, brush-edit the image
        </Button>
      </Tooltip>
      <Text size="xs" c="dimmed" mb="md">
        Saves immediately as its own new version when confirmed there - independent of any caption
        edits below.
      </Text>

      <Tabs value={tab} onChange={setTab}>
        <Tabs.List grow>
          <Tabs.Tab value="manual" leftSection={<IconEdit size={14} />}>
            Quick edit
          </Tabs.Tab>
          <Tabs.Tab value="ai" leftSection={<IconWand size={14} />}>
            Ask AI to edit
          </Tabs.Tab>
        </Tabs.List>

        <Tabs.Panel value="manual" pt="md">
          <Stack>
            <Textarea
              label="Caption"
              autosize
              minRows={4}
              value={caption}
              onChange={(e) => setCaption(e.currentTarget.value)}
            />
            <TagsInput
              label="Hashtags"
              description="Press Enter to add one - shown without the # (added automatically)"
              value={hashtags}
              onChange={setHashtags}
            />
            <TextInput
              label="Image text"
              description="What should be written on the image"
              value={imageText}
              onChange={(e) => setImageText(e.currentTarget.value)}
            />
            <TextInput
              label="Internal note"
              description="Not shown publicly - just for your own reference"
              value={postDescription}
              onChange={(e) => setPostDescription(e.currentTarget.value)}
            />
            <Group justify="flex-end" mt="xs">
              <Button variant="default" onClick={onClose}>
                Cancel
              </Button>
              <Button
                leftSection={<IconEdit size={16} />}
                loading={submitting}
                onClick={() =>
                  onManualSubmit(
                    {
                      caption,
                      hashtags,
                      image_text: imageText,
                      post_description: postDescription,
                    },
                    false,
                    null,
                  )
                }
              >
                Save as new version
              </Button>
            </Group>
          </Stack>
        </Tabs.Panel>

        <Tabs.Panel value="ai" pt="md">
          <Stack>
            <Alert icon={<IconInfoCircle size={16} />} color="violet" variant="light">
              Describe the change in plain English - e.g. "make it shorter", "open with a question",
              "add a stronger call to action". The AI stays grounded in the topic's own source
              material; it won't invent new facts.
            </Alert>
            <Textarea
              label="What should change?"
              autosize
              minRows={3}
              placeholder="e.g. Make the opening hook a question and keep the tone more casual."
              value={changeRequest}
              onChange={(e) => setChangeRequest(e.currentTarget.value)}
            />
            <Group justify="flex-end" mt="xs">
              <Button variant="default" onClick={onClose}>
                Cancel
              </Button>
              <Button
                leftSection={<IconWand size={16} />}
                loading={submitting}
                disabled={!changeRequest.trim()}
                onClick={() => onAISubmit(changeRequest, false, null)}
              >
                Apply with AI
              </Button>
            </Group>
          </Stack>
        </Tabs.Panel>
      </Tabs>
    </Modal>
  );
}
