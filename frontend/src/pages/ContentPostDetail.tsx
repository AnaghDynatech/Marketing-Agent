import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  Title,
  Text,
  Group,
  Stack,
  SimpleGrid,
  Card,
  Badge,
  Skeleton,
  Tabs,
  Box,
  Button,
  CopyButton,
  ActionIcon,
  Tooltip,
  Divider,
  Switch,
  SegmentedControl,
  Popover,
  VisuallyHidden,
  Paper,
  Spoiler,
  List,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconArrowLeft,
  IconCheck,
  IconCopy,
  IconCircleCheck,
  IconRefresh,
  IconEdit,
  IconWand,
  IconPhoto,
  IconTrash,
  IconTag,
  IconLayoutGrid,
  IconBan,
} from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import LinkedInPostPreview, { splitCaptionAndLink, hookFits } from "../components/LinkedInPostPreview";
import ImageLightbox from "../components/ImageLightbox";
import EditVersionModal from "../components/EditVersionModal";
import { NeedsAttention } from "../components/NeedsAttention";
import { CONTENT_STATUS_COLOR, CHOSEN_BADGE_COLOR, hookFitsColor } from "../lib/statusColors";

const FALLBACK_CONFIG: api.ContentConfig = {
  fold_desktop_chars: 200,
  fold_mobile_chars: 140,
  max_caption_chars: 3000,
  min_versions_per_post: 1,
  max_versions_per_post: 5,
  layouts: [],
  layout_labels: {},
};

const LAYOUT_LABELS: Record<string, string> = {
  headline_boxes: "Headline + 3 boxes",
  carousel: "Carousel",
  one_pager: "One-pager",
  event_or_webinar: "Event / webinar",
};

function graphicText(g: api.Graphic): string[] {
  const lines: string[] = [];
  if (g.headline) lines.push(g.headline);
  if (g.subheadline) lines.push(g.subheadline);
  for (const b of g.boxes ?? []) lines.push(b.detail ? `${b.title}: ${b.detail}` : b.title);
  if (g.bottom_line) lines.push(g.bottom_line);
  (g.slides ?? []).forEach((s, i) => lines.push(`${i + 1}. ${s.title} - ${s.body}`));
  for (const sec of g.sections ?? []) {
    lines.push(sec.title);
    if (sec.body) lines.push(sec.body);
    for (const bullet of sec.bullets ?? []) lines.push(`- ${bullet}`);
  }
  for (const d of g.details ?? []) lines.push(d);
  if (g.cta_line) lines.push(g.cta_line);
  if (g.contact) lines.push(g.contact);
  return lines;
}

function GraphicAndVisualDirection({
  layout,
  graphic,
  visualDirection,
}: {
  layout: string | null;
  graphic: api.Graphic;
  visualDirection: api.VisualDirection;
}) {
  const lines = graphicText(graphic);
  const hasVisualDirection =
    visualDirection && (visualDirection.primary_visual || visualDirection.eye_catcher_needed || visualDirection.avoid?.length);
  if (!layout && lines.length === 0 && !hasVisualDirection) return null;

  return (
    <Box mt={8}>
      <Spoiler maxHeight={0} showLabel="Show image content" hideLabel="Hide">
        <Stack gap={6}>
          {layout && (
            <Badge size="xs" variant="light" color="gray" leftSection={<IconLayoutGrid size={12} />}>
              {LAYOUT_LABELS[layout] ?? layout}
            </Badge>
          )}

          {lines.length > 0 && (
            <List size="xs" spacing={2}>
              {lines.map((line, i) => (
                <List.Item key={i}>{line}</List.Item>
              ))}
            </List>
          )}

          {hasVisualDirection && (
            <Stack gap={2} mt={4}>
              <Text size="xs" fw={600} c="dimmed">
                What the image should show
              </Text>
              {visualDirection.eye_catcher_needed && visualDirection.eye_catcher_text && (
                <Badge size="xs" variant="outline" color="violet" leftSection={<IconTag size={10} />} w="fit-content">
                  {visualDirection.eye_catcher_text}
                </Badge>
              )}
              {visualDirection.primary_visual && (
                <Text size="xs" c="dimmed">
                  Picture: {visualDirection.primary_visual}
                </Text>
              )}
              {visualDirection.avoid?.length > 0 && (
                <Group gap={4} wrap="wrap">
                  <IconBan size={12} style={{ opacity: 0.6 }} />
                  <Text size="xs" c="dimmed">
                    Avoid: {visualDirection.avoid.join("; ")}
                  </Text>
                </Group>
              )}
            </Stack>
          )}
        </Stack>
      </Spoiler>
    </Box>
  );
}

export default function ContentPostDetail() {
  const { postId } = useParams<{ postId: string }>();
  const navigate = useNavigate();
  const { token, user } = useAuth();
  const canReview = user?.role === "marketing_head" || user?.role === "admin";

  const [detail, setDetail] = useState<api.ContentPostDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [config, setConfig] = useState<api.ContentConfig>(FALLBACK_CONFIG);
  const [activeTab, setActiveTab] = useState<string | null>(null);

  const [choosing, setChoosing] = useState<number | null>(null);
  const [regenerating, setRegenerating] = useState<number | null>(null);
  const [generatingImage, setGeneratingImage] = useState<number | null>(null);
  const [deletingVersion, setDeletingVersion] = useState<number | null>(null);
  const [confirmDeleteVersion, setConfirmDeleteVersion] = useState<number | null>(null);
  const [liveMessage, setLiveMessage] = useState("");

  const [device, setDevice] = useState<"desktop" | "mobile">("desktop");
  const [compareMode, setCompareMode] = useState(false);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [lightboxImage, setLightboxImage] = useState<string | null>(null);
  const [editingVersion, setEditingVersion] = useState<{ platform: string; version: api.ContentVersion } | null>(
    null,
  );

  const cardRefs = useRef<Record<number, HTMLDivElement | null>>({});
  const foldChars = device === "desktop" ? config.fold_desktop_chars : config.fold_mobile_chars;

  function load(silent = false) {
    if (!postId) return;
    if (!silent) setLoading(true);
    api
      .getContentPost(Number(postId))
      .then((post) => {
        setDetail(post);
        setActiveTab((prev) => prev ?? post.platforms[0]?.platform ?? null);
        if (!silent) {
          const count = post.platforms[0]?.versions.length ?? 0;
          setLiveMessage(`Loaded ${count} version${count === 1 ? "" : "s"} for review.`);
        }
      })
      .catch((err) => {
        if (!silent) {
          notifications.show({
            title: "Could not open post",
            message: err instanceof ApiError ? err.message : "Failed to load this post.",
            color: "red",
          });
        }
      })
      .finally(() => {
        if (!silent) setLoading(false);
      });
  }

  useEffect(() => {
    load();
    const interval = setInterval(() => load(true), 20_000);
    api.getContentConfig().then(setConfig).catch(() => setConfig(FALLBACK_CONFIG));
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [postId]);

  // The canvas editor (its own browser window/tab) saves a new version
  // itself once the user confirms there, then posts this back so the new
  // version shows up here without a manual refresh, and the Edit dialog
  // (now pointless - the edit it was open for is already saved) closes.
  useEffect(() => {
    function handleMessage(e: MessageEvent) {
      if (e.origin !== window.location.origin) return;
      if (e.data?.type !== "image-canvas-version-saved" || e.data.postId !== Number(postId)) return;
      setEditingVersion(null);
      load();
      notifications.show({
        title: "New version saved",
        message: "Your canvas edit was saved as a new version.",
        color: "green",
      });
    }
    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [postId]);

  // "Choose this version" for everyone - creates a pending request instead
  // of choosing directly. Only a marketing_head/admin approving it from the
  // Approvals page actually moves it into Approved Content.
  async function handleRequestApproval(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setChoosing(versionNumber);
    try {
      const updated = await api.requestApproval(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Version ${versionNumber} submitted for approval.`);
      notifications.show({
        title: "Submitted for approval",
        message: `Version ${versionNumber} is now awaiting review by Marketing Head/Admin.`,
        color: "violet",
      });
    } catch (err) {
      notifications.show({
        title: "Could not submit this version for approval",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    } finally {
      setChoosing(null);
    }
  }

  // Un-choosing an already-approved version - restricted server-side to
  // marketing_head/admin (the UI only offers this to those roles too).
  async function handleRevoke(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setChoosing(versionNumber);
    try {
      const updated = await api.chooseVersion(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Version ${versionNumber} un-chosen.`);
      notifications.show({
        title: "Version un-chosen",
        message: `Version ${versionNumber} is no longer approved - removed from Approved Content.`,
        color: "gray",
      });
    } catch (err) {
      notifications.show({
        title: "Could not un-choose this version",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    } finally {
      setChoosing(null);
    }
  }

  // Both an AI-model action (writing/generating), so both use the same
  // persistent background toast as everything else here - the per-button
  // spinner stays too, for whoever's still looking at the page, but the
  // toast is what tells you it's safe to navigate away entirely.
  async function handleRegenerate(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setRegenerating(versionNumber);
    const notifId = `regenerate-${Date.now()}`;
    notifications.show({
      id: notifId,
      title: "Generating a new version...",
      message: "Feel free to keep working - this runs in the background.",
      loading: true,
      autoClose: false,
      withCloseButton: false,
    });
    try {
      const updated = await api.regenerateVersion(token, detail.id, platform, versionNumber);
      setDetail(updated);
      const newest = updated.platforms.find((p) => p.platform === platform)?.versions.at(-1);
      setLiveMessage(`New version ${newest?.version_number ?? ""} generated.`);
      notifications.update({
        id: notifId,
        loading: false,
        autoClose: 6000,
        color: "green",
        title: "New version generated",
        message: `Added as version ${newest?.version_number ?? "?"} - the original was kept.`,
      });
    } catch (err) {
      notifications.update({
        id: notifId,
        loading: false,
        autoClose: false,
        color: "red",
        title: "Could not regenerate",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setRegenerating(null);
    }
  }

  async function handleGenerateImage(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setGeneratingImage(versionNumber);
    const notifId = `generate-image-${Date.now()}`;
    notifications.show({
      id: notifId,
      title: "Generating image...",
      message: "Feel free to keep working - this runs in the background.",
      loading: true,
      autoClose: false,
      withCloseButton: false,
    });
    try {
      const updated = await api.generateImage(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Image generated for version ${versionNumber}.`);
      notifications.update({
        id: notifId,
        loading: false,
        autoClose: 6000,
        color: "green",
        title: "Image generated",
        message: `Version ${versionNumber} now has an image.`,
      });
    } catch (err) {
      notifications.update({
        id: notifId,
        loading: false,
        autoClose: false,
        color: "red",
        title: "Could not generate an image",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setGeneratingImage(null);
    }
  }

  // Both edit paths fire the request and close the modal right away - the
  // edit (and optional image regeneration) finishes in the background as an
  // updating toast, same pattern as content generation, so the user is never
  // stuck waiting on this dialog.
  function handleManualEdit(
    fields: api.ManualEditFields,
    regenerateImage: boolean,
    stagedImageLink: api.StagedImage | null,
  ) {
    if (!token || !detail || !editingVersion) return;
    const { platform, version } = editingVersion;
    setEditingVersion(null);

    const notifId = `edit-manual-${Date.now()}`;
    notifications.show({
      id: notifId,
      title: "Saving your edit...",
      message: regenerateImage
        ? "Applying your changes and generating a new image. Feel free to keep working."
        : "Applying your changes. Feel free to keep working.",
      loading: true,
      autoClose: false,
      withCloseButton: false,
    });

    api
      .editVersionManual(
        token,
        detail.id,
        platform,
        version.version_number,
        fields,
        regenerateImage,
        stagedImageLink,
      )
      .then((updated) => {
        setDetail(updated);
        const newest = updated.platforms.find((p) => p.platform === platform)?.versions.at(-1);
        setLiveMessage(`New version ${newest?.version_number ?? ""} created from your edit.`);
        notifications.update({
          id: notifId,
          loading: false,
          autoClose: 6000,
          color: "green",
          title: "Edit saved",
          message: `Added as version ${newest?.version_number ?? "?"}.`,
        });
      })
      .catch((err) => {
        notifications.update({
          id: notifId,
          loading: false,
          autoClose: false,
          color: "red",
          title: "Could not save this edit",
          message: err instanceof ApiError ? err.message : "Please try again.",
        });
      });
  }

  function handleAIEdit(
    changeRequest: string,
    regenerateImage: boolean,
    stagedImageLink: api.StagedImage | null,
  ) {
    if (!token || !detail || !editingVersion) return;
    const { platform, version } = editingVersion;
    setEditingVersion(null);

    const notifId = `edit-ai-${Date.now()}`;
    notifications.show({
      id: notifId,
      title: "Edit Agent is working...",
      message: regenerateImage
        ? "Rewriting this version and generating a new image. Feel free to keep working."
        : "Rewriting this version. Feel free to keep working.",
      loading: true,
      autoClose: false,
      withCloseButton: false,
    });

    api
      .editVersionAI(
        token,
        detail.id,
        platform,
        version.version_number,
        changeRequest,
        regenerateImage,
        stagedImageLink,
      )
      .then((updated) => {
        setDetail(updated);
        const newest = updated.platforms.find((p) => p.platform === platform)?.versions.at(-1);
        setLiveMessage(`New version ${newest?.version_number ?? ""} created by the Edit Agent.`);
        notifications.update({
          id: notifId,
          loading: false,
          autoClose: 6000,
          color: "green",
          title: "Edit applied",
          message: `Added as version ${newest?.version_number ?? "?"}.`,
        });
      })
      .catch((err) => {
        notifications.update({
          id: notifId,
          loading: false,
          autoClose: false,
          color: "red",
          title: "Could not apply this edit",
          message: err instanceof ApiError ? err.message : "Please try again.",
        });
      });
  }

  async function handleDeleteVersion(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setDeletingVersion(versionNumber);
    try {
      const updated = await api.deleteVersion(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Version ${versionNumber} deleted.`);
      notifications.show({
        title: "Version deleted",
        message: `Version ${versionNumber} was removed.`,
        color: "gray",
      });
      setConfirmDeleteVersion(null);
    } catch (err) {
      notifications.show({
        title: "Could not delete this version",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    } finally {
      setDeletingVersion(null);
    }
  }

  function toggleExpand(versionNumber: number) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(versionNumber)) next.delete(versionNumber);
      else next.add(versionNumber);
      return next;
    });
  }

  function focusCard(versionNumbers: number[], currentIndex: number, delta: number) {
    const nextIndex = Math.max(0, Math.min(versionNumbers.length - 1, currentIndex + delta));
    cardRefs.current[versionNumbers[nextIndex]]?.focus();
  }

  return (
    <Stack gap="lg" maw={1200} mx="auto">
      <VisuallyHidden component="div" aria-live="polite">
        {liveMessage}
      </VisuallyHidden>

      <Group gap={8}>
        <ActionIcon variant="subtle" color="gray" onClick={() => navigate("/content")} aria-label="Back to Content">
          <IconArrowLeft size={18} />
        </ActionIcon>
        <Box>
          <Title order={3}>{detail?.topic_name ?? "Review versions"}</Title>
          {detail?.topic_caption && (
            <Text size="xs" c="dimmed">
              {detail.topic_caption}
            </Text>
          )}
        </Box>
      </Group>

      {loading ? (
        <SimpleGrid cols={{ base: 1, md: 3 }} spacing="md">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} height={420} radius="md" />
          ))}
        </SimpleGrid>
      ) : detail ? (
        <Stack gap="md">
          <Paper withBorder radius="md" p="lg">
            <Group justify="space-between" wrap="wrap">
              <SegmentedControl
                size="xs"
                value={device}
                onChange={(v) => setDevice(v as "desktop" | "mobile")}
                data={[
                  { label: "Desktop", value: "desktop" },
                  { label: "Mobile", value: "mobile" },
                ]}
              />
              <Switch
                size="sm"
                label="Compare"
                checked={compareMode}
                onChange={(e) => setCompareMode(e.currentTarget.checked)}
              />
            </Group>
          </Paper>

          <Tabs value={activeTab} onChange={setActiveTab}>
            <Tabs.List>
              {detail.platforms.map((pp) => (
                <Tabs.Tab key={pp.platform} value={pp.platform}>
                  <Group gap={6}>
                    {pp.platform}
                    <Badge size="xs" color={CONTENT_STATUS_COLOR[pp.status] ?? "gray"} variant="light">
                      {pp.status}
                    </Badge>
                  </Group>
                </Tabs.Tab>
              ))}
            </Tabs.List>

            {detail.platforms.map((pp) => {
              const versionNumbers = pp.versions.map((v) => v.version_number);
              return (
                <Tabs.Panel key={pp.platform} value={pp.platform} pt="md">
                  <SimpleGrid cols={{ base: 1, md: pp.versions.length > 1 ? 3 : 1 }} spacing="md">
                    {pp.versions.map((v, idx) => (
                      <VersionCard
                        key={v.version_number}
                        version={v}
                        foldChars={foldChars}
                        compareMode={compareMode}
                        isExpanded={expanded.has(v.version_number)}
                        onToggleExpand={() => toggleExpand(v.version_number)}
                        choosing={choosing === v.version_number}
                        regenerating={regenerating === v.version_number}
                        generatingImage={generatingImage === v.version_number}
                        deleting={deletingVersion === v.version_number}
                        canDelete={pp.versions.length > 1}
                        confirmingDelete={confirmDeleteVersion === v.version_number}
                        onConfirmDeleteChange={(open) => setConfirmDeleteVersion(open ? v.version_number : null)}
                        canReview={canReview}
                        onChoose={() => handleRequestApproval(pp.platform, v.version_number)}
                        onRevoke={() => handleRevoke(pp.platform, v.version_number)}
                        onRegenerate={() => handleRegenerate(pp.platform, v.version_number)}
                        onGenerateImage={() => handleGenerateImage(pp.platform, v.version_number)}
                        onEdit={() => setEditingVersion({ platform: pp.platform, version: v })}
                        onDelete={() => handleDeleteVersion(pp.platform, v.version_number)}
                        onImageClick={() => v.image_url && setLightboxImage(api.imageUrl(v.image_url))}
                        cardRef={(el) => (cardRefs.current[v.version_number] = el)}
                        onArrowNav={(delta) => focusCard(versionNumbers, idx, delta)}
                      />
                    ))}
                  </SimpleGrid>
                </Tabs.Panel>
              );
            })}
          </Tabs>
        </Stack>
      ) : (
        <Text c="dimmed">Post not found.</Text>
      )}

      <ImageLightbox src={lightboxImage} onClose={() => setLightboxImage(null)} />

      <EditVersionModal
        opened={!!editingVersion}
        onClose={() => setEditingVersion(null)}
        version={editingVersion?.version ?? null}
        submitting={false}
        postId={detail?.id ?? 0}
        platform={editingVersion?.platform}
        onManualSubmit={handleManualEdit}
        onAISubmit={handleAIEdit}
      />
    </Stack>
  );
}

function VersionCard({
  version,
  foldChars,
  compareMode,
  isExpanded,
  onToggleExpand,
  choosing,
  regenerating,
  generatingImage,
  deleting,
  canDelete,
  confirmingDelete,
  onConfirmDeleteChange,
  canReview,
  onChoose,
  onRevoke,
  onRegenerate,
  onGenerateImage,
  onEdit,
  onDelete,
  onImageClick,
  cardRef,
  onArrowNav,
}: {
  version: api.ContentVersion;
  foldChars: number;
  compareMode: boolean;
  isExpanded: boolean;
  onToggleExpand: () => void;
  choosing: boolean;
  regenerating: boolean;
  generatingImage: boolean;
  deleting: boolean;
  canDelete: boolean;
  confirmingDelete: boolean;
  onConfirmDeleteChange: (open: boolean) => void;
  canReview: boolean;
  onChoose: () => void;
  onRevoke: () => void;
  onRegenerate: () => void;
  onGenerateImage: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onImageClick: () => void;
  cardRef: (el: HTMLDivElement | null) => void;
  onArrowNav: (delta: number) => void;
}) {
  const { body, link } = splitCaptionAndLink(version.caption);
  const charCount = version.caption.length;
  const needsAttention =
    version.grounding_warning || version.validation_warnings.length > 0 || version.missing_info.length > 0;
  const fits = hookFits(body, foldChars);

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      onArrowNav(1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      onArrowNav(-1);
    } else if (e.key === "Enter") {
      e.preventDefault();
      onChoose();
    }
  }

  return (
    <Card
      withBorder
      radius="md"
      padding={0}
      style={{ overflow: "hidden" }}
      ref={cardRef}
      tabIndex={0}
      role="group"
      aria-label={`Version ${version.version_number}${version.is_chosen ? ", chosen" : ""}`}
      onKeyDown={handleKeyDown}
      styles={{ root: { outlineOffset: 2 } }}
    >
      <Box
        p="sm"
        style={{
          background: version.is_chosen ? "var(--mantine-color-green-light)" : "var(--mantine-color-gray-light)",
        }}
      >
        <Group justify="space-between">
          <Badge variant="default" size="sm" className="ui-tabular">
            Version {version.version_number}
          </Badge>
          <Group gap={6}>
            {version.is_chosen && (
              <Badge color={CHOSEN_BADGE_COLOR} variant="filled" size="sm" leftSection={<IconCircleCheck size={12} />}>
                Chosen
              </Badge>
            )}
          </Group>
        </Group>
      </Box>

      {needsAttention && (
        <Box p="md" pb={0}>
          <NeedsAttention tone="warning" title="Needs a look">
            <Stack gap={4}>
              {version.grounding_warning && (
                <Text size="xs">
                  <strong>Unverified claim(s):</strong> these snippets weren't found in the source
                  material: {version.unsupported_snippets.join("; ")}
                </Text>
              )}
              {version.validation_warnings.map((w, i) => (
                <Text size="xs" key={i}>
                  {w}
                </Text>
              ))}
              {version.missing_info.length > 0 && <Text size="xs">Needs: {version.missing_info.join(" ")}</Text>}
            </Stack>
          </NeedsAttention>
        </Box>
      )}

      <Box p="md">
        <LinkedInPostPreview
          body={body}
          link={link}
          hashtags={version.hashtags}
          imageText={version.image_text}
          imageSrc={version.image_url ? api.imageUrl(version.image_url) : null}
          foldChars={foldChars}
          expanded={isExpanded}
          compareMode={compareMode}
          onToggleExpand={onToggleExpand}
          onImageClick={onImageClick}
        />

        {version.image_brief && (
          <Tooltip label={version.image_brief} multiline w={280}>
            <Text size="xs" mt={4} fs="italic" lineClamp={1} style={{ cursor: "help" }}>
              Image brief: {version.image_brief}
            </Text>
          </Tooltip>
        )}

        <GraphicAndVisualDirection
          layout={version.layout}
          graphic={version.graphic}
          visualDirection={version.visual_direction}
        />

        <Group justify="space-between" mt={8}>
          <Badge size="xs" color={hookFitsColor(fits)} variant="light">
            {fits ? "Hook fits" : "Hook too long"}
          </Badge>
          <Text size="xs" fw={500} className="ui-tabular">
            {charCount} chars
          </Text>
        </Group>

        <Text size="xs" mt={8} style={{ whiteSpace: "normal" }}>
          {version.post_description}
        </Text>
      </Box>

      <Divider />

      <Box p="sm">
        <Group justify="space-between" wrap="wrap" gap={6}>
          <Group gap={8}>
            <Group gap={2}>
              <CopyButton value={version.caption} timeout={1500}>
                {({ copied, copy }) => (
                  <Tooltip label={copied ? "Copied" : "Copy caption"}>
                    <ActionIcon variant="subtle" color={copied ? "green" : "gray"} onClick={copy} aria-label="Copy caption">
                      {copied ? <IconCheck size={16} /> : <IconCopy size={16} />}
                    </ActionIcon>
                  </Tooltip>
                )}
              </CopyButton>
              <Tooltip label="Regenerate (adds a new version, keeps the others)">
                <ActionIcon
                  variant="subtle"
                  color="violet"
                  onClick={onRegenerate}
                  loading={regenerating}
                  aria-label="Regenerate"
                >
                  <IconRefresh size={16} />
                </ActionIcon>
              </Tooltip>
              <Tooltip label={version.image_url ? "Regenerate image" : "Generate image"}>
                <ActionIcon
                  variant="subtle"
                  color="violet"
                  onClick={onGenerateImage}
                  loading={generatingImage}
                  aria-label="Generate image"
                >
                  <IconPhoto size={16} />
                </ActionIcon>
              </Tooltip>
              <Tooltip label="Edit this version (adds a new version)">
                <ActionIcon variant="subtle" color="violet" onClick={onEdit} aria-label="Edit">
                  <IconEdit size={16} />
                </ActionIcon>
              </Tooltip>
              <Tooltip label="Coming soon - the Enhance agent isn't built yet">
                <ActionIcon variant="subtle" color="gray" disabled aria-label="Enhance (coming soon)">
                  <IconWand size={16} />
                </ActionIcon>
              </Tooltip>
            </Group>
            <Divider orientation="vertical" />
            <Popover opened={confirmingDelete} onChange={onConfirmDeleteChange} withArrow position="bottom-start">
              <Popover.Target>
                <Tooltip label={canDelete ? "Delete this version" : "Can't delete the only version"}>
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    disabled={!canDelete}
                    loading={deleting}
                    onClick={() => onConfirmDeleteChange(true)}
                    aria-label="Delete version"
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                </Tooltip>
              </Popover.Target>
              <Popover.Dropdown>
                <Text size="sm" mb={8}>
                  Delete version {version.version_number}? This can't be undone.
                </Text>
                <Group gap={6} justify="flex-end">
                  <Button size="xs" variant="default" onClick={() => onConfirmDeleteChange(false)}>
                    Cancel
                  </Button>
                  <Button size="xs" color="red" onClick={onDelete}>
                    Delete
                  </Button>
                </Group>
              </Popover.Dropdown>
            </Popover>
          </Group>
          <Tooltip
            label={
              version.is_chosen
                ? canReview
                  ? "Click to un-choose"
                  : "Approved - only Marketing Head/Admin can un-choose"
                : version.pending_approval
                  ? "Awaiting review by Marketing Head/Admin"
                  : "Submit this version for approval"
            }
          >
            <Button
              size="xs"
              variant={version.is_chosen ? "light" : "filled"}
              color={version.is_chosen ? "green" : "violet"}
              loading={choosing}
              disabled={version.pending_approval || (version.is_chosen && !canReview)}
              onClick={version.is_chosen ? onRevoke : onChoose}
              leftSection={version.is_chosen ? <IconCircleCheck size={14} /> : undefined}
            >
              {version.is_chosen
                ? "Chosen"
                : version.pending_approval
                  ? "Pending approval..."
                  : "Choose this version"}
            </Button>
          </Tooltip>
        </Group>
      </Box>
    </Card>
  );
}
