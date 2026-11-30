import { useEffect, useState } from "react";
import { Modal, Tabs, Stack, TextInput, Textarea, TagsInput, Button, Group, Text, Alert, Switch, Tooltip } from "@mantine/core";
import { IconEdit, IconWand, IconInfoCircle, IconPhoto, IconBrush, IconCircleCheck } from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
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
  const [regenerateImageManual, setRegenerateImageManual] = useState(false);
  const [regenerateImageAI, setRegenerateImageAI] = useState(false);
  const [stagedImage, setStagedImage] = useState<api.StagedImage | null>(null);
  const [stagedImageUrl, setStagedImageUrl] = useState<string | null>(null);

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
      setRegenerateImageManual(false);
      setRegenerateImageAI(false);
      setStagedImage(null);
      setStagedImageUrl(null);
      setTab("manual");
    }
  }, [version, opened]);

  // The canvas editor runs in its own browser window (opened via
  // window.open below), not a modal-on-modal - it reports back here with
  // postMessage once the user clicks "Use this image" there.
  useEffect(() => {
    function handleMessage(e: MessageEvent) {
      if (e.origin !== window.location.origin) return;
      if (e.data?.type !== "image-canvas-result" || e.data.postId !== postId) return;
      setStagedImage({
        imageLink: e.data.imageLink,
        backgroundImageLink: e.data.backgroundImageLink ?? null,
        layers: e.data.layers ?? null,
      });
      setStagedImageUrl(e.data.imageUrl);
      notifications.show({
        title: "Canvas edit applied",
        message: "Your edited image will be used for this version.",
        color: "green",
      });
    }
    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
  }, [postId]);

  if (!version) return null;

  const canOpenCanvas = !!version.image_url;

  function openCanvasWindow() {
    if (!version?.image_url) return;
    const link = stagedImage?.imageLink ?? version.image_url.replace(/^\/content\/images\//, "");
    const url = stagedImageUrl ?? api.imageUrl(version.image_url);
    const params = new URLSearchParams({
      postId: String(postId),
      imageLink: link,
      imageUrl: url,
      version: String(version.version_number),
    });
    if (platform) params.set("platform", platform);

    // Offer the Layers tab only while there's an unbroken chain back to a
    // background/layers set - either this version's own (nothing staged
    // yet) or a previous Layers-tool result (still layer-editable). A
    // staged AI-brush result breaks that chain (flat picture, no layers).
    const backgroundLink = stagedImage ? stagedImage.backgroundImageLink : version.background_image_link;
    const layersForWindow = stagedImage ? stagedImage.layers : version.image_layers;
    if (backgroundLink && layersForWindow && layersForWindow.length > 0) {
      params.set("backgroundImageLink", backgroundLink);
      params.set("layers", JSON.stringify(layersForWindow));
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
            <Switch
              label="Also regenerate the image with AI to match this edit"
              description={
                stagedImage
                  ? "Using your canvas-edited image for this version."
                  : "Uses the Image Prompt + Visual agents (gpt-image-2) to draw a new image from the text above"
              }
              checked={regenerateImageManual}
              onChange={(e) => setRegenerateImageManual(e.currentTarget.checked)}
            />
            {regenerateImageManual && (
              <Tooltip
                label="Generate an image for this version first"
                disabled={canOpenCanvas}
              >
                <Button
                  variant="light"
                  color="violet"
                  leftSection={stagedImage ? <IconCircleCheck size={16} /> : <IconBrush size={16} />}
                  onClick={openCanvasWindow}
                  disabled={!canOpenCanvas}
                  w="fit-content"
                >
                  {stagedImage ? "Edited in canvas - edit again" : "Open in Canvas, edit with AI"}
                </Button>
              </Tooltip>
            )}
            <Group justify="flex-end" mt="xs">
              <Button variant="default" onClick={onClose}>
                Cancel
              </Button>
              <Button
                leftSection={regenerateImageManual ? <IconPhoto size={16} /> : <IconEdit size={16} />}
                loading={submitting}
                onClick={() =>
                  onManualSubmit(
                    {
                      caption,
                      hashtags,
                      image_text: imageText,
                      post_description: postDescription,
                    },
                    regenerateImageManual,
                    stagedImage,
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
            <Switch
              label="Also regenerate the image with AI to match this edit"
              description={
                stagedImage
                  ? "Using your canvas-edited image for this version."
                  : "Uses the Image Prompt + Visual agents (gpt-image-2) to draw a new image from the rewritten text"
              }
              checked={regenerateImageAI}
              onChange={(e) => setRegenerateImageAI(e.currentTarget.checked)}
            />
            {regenerateImageAI && (
              <Tooltip
                label="Generate an image for this version first"
                disabled={canOpenCanvas}
              >
                <Button
                  variant="light"
                  color="violet"
                  leftSection={stagedImage ? <IconCircleCheck size={16} /> : <IconBrush size={16} />}
                  onClick={openCanvasWindow}
                  disabled={!canOpenCanvas}
                  w="fit-content"
                >
                  {stagedImage ? "Edited in canvas - edit again" : "Open in Canvas, edit with AI"}
                </Button>
              </Tooltip>
            )}
            <Group justify="flex-end" mt="xs">
              <Button variant="default" onClick={onClose}>
                Cancel
              </Button>
              <Button
                leftSection={<IconWand size={16} />}
                loading={submitting}
                disabled={!changeRequest.trim()}
                onClick={() => onAISubmit(changeRequest, regenerateImageAI, stagedImage)}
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
