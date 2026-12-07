import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button, Menu, SegmentedControl, Switch, Tabs, Tooltip } from "@mantine/core";
import { notify } from "../lib/notify";
import {
  IconArrowLeft,
  IconBan,
  IconBrandLinkedin,
  IconCircleCheck,
  IconDeviceDesktop,
  IconDeviceMobile,
  IconDots,
  IconEdit,
  IconFileText,
  IconHourglassHigh,
  IconMoodEmpty,
  IconPhoto,
  IconRefresh,
  IconSend,
  IconTrash,
  IconWand,
  IconWorld,
  type Icon,
} from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import LinkedInPostPreview, { splitCaptionAndLink, hookFits } from "../components/LinkedInPostPreview";
import ImageLightbox from "../components/ImageLightbox";
import EditVersionModal from "../components/EditVersionModal";
import { hookStatusValue, versionStatusValue } from "../lib/status";
import { formatTime } from "../lib/format";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { FreshnessIndicator } from "../components/ui/FreshnessIndicator";
import { StatusChip } from "../components/ui/StatusChip";
import { Notice } from "../components/ui/Notice";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { IconButton } from "../components/ui/IconButton";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { Disclosure } from "../components/ui/Disclosure";
import { ReviewPanel } from "../components/ReviewPanel";
import { Chip } from "../components/ui/Chip";
import { CopyCaptionButton } from "../components/ui/CopyCaptionButton";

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

const PLATFORM_ICON: Record<string, Icon> = {
  LinkedIn: IconBrandLinkedin,
};

// What the generated image should contain: layout, the text on it, and the
// visual direction. Collapsed by default.
function ImageContent({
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
    <Disclosure title="Image content" meta={layout ? <Chip>{LAYOUT_LABELS[layout] ?? layout}</Chip> : undefined}>
      {lines.length > 0 && (
        <div>
          <h4>Text on the image</h4>
          <ul>
            {lines.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </div>
      )}
      {hasVisualDirection && (
        <div>
          <h4>What the image should show</h4>
          {visualDirection.eye_catcher_needed && visualDirection.eye_catcher_text && (
            <p>
              Eye-catcher: <strong>{visualDirection.eye_catcher_text}</strong>
            </p>
          )}
          {visualDirection.primary_visual && <p>Picture: {visualDirection.primary_visual}</p>}
          {visualDirection.avoid?.length > 0 && (
            <p>
              <IconBan size={12} stroke={1.75} aria-hidden="true" /> Avoid: {visualDirection.avoid.join("; ")}
            </p>
          )}
        </div>
      )}
    </Disclosure>
  );
}

export default function ContentPostDetail() {
  const { postId } = useParams<{ postId: string }>();
  const navigate = useNavigate();
  const { token } = useAuth();

  const [detail, setDetail] = useState<api.ContentPostDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [config, setConfig] = useState<api.ContentConfig>(FALLBACK_CONFIG);
  const [activeTab, setActiveTab] = useState<string | null>(null);

  const [choosing, setChoosing] = useState<number | null>(null);
  const [regenerating, setRegenerating] = useState<number | null>(null);
  const [generatingImage, setGeneratingImage] = useState<number | null>(null);
  const [deletingVersion, setDeletingVersion] = useState<number | null>(null);
  const [confirmDeleteVersion, setConfirmDeleteVersion] = useState<{ platform: string; versionNumber: number } | null>(
    null,
  );
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [liveMessage, setLiveMessage] = useState("");

  const [device, setDevice] = useState<"desktop" | "mobile">("desktop");
  const [compareMode, setCompareMode] = useState(false);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [lightboxImage, setLightboxImage] = useState<string | null>(null);
  const [editingVersion, setEditingVersion] = useState<{ platform: string; version: api.ContentVersion } | null>(
    null,
  );

  const cardRefs = useRef<Record<number, HTMLElement | null>>({});
  const foldChars = device === "desktop" ? config.fold_desktop_chars : config.fold_mobile_chars;

  function load(silent = false) {
    if (!postId) return;
    if (!silent) setLoading(true);
    api
      .getContentPost(Number(postId))
      .then((post) => {
        setDetail(post);
        setUpdatedAt(new Date());
        setActiveTab((prev) => prev ?? post.platforms[0]?.platform ?? null);
        if (!silent) {
          const count = post.platforms[0]?.versions.length ?? 0;
          setLiveMessage(`Loaded ${count} version${count === 1 ? "" : "s"} for review.`);
        }
      })
      .catch((err) => {
        if (!silent) {
          notify.error({
            title: "Could not open post",
            message: err instanceof ApiError ? err.message : "Failed to load this post.",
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
      notify.success({
        title: "New version saved",
        message: "Your canvas edit was saved as a new version.",
      });
    }
    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [postId]);

  // Choose the version that will go to review (any signed-in user). One version is chosen at a time:
  // choosing another replaces it. Nothing is sent to anyone until the creator submits it.
  async function handleChoose(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setChoosing(versionNumber);
    try {
      const updated = await api.chooseVersion(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Version ${versionNumber} chosen.`);
      notify.neutral({
        title: `Version ${versionNumber} chosen`,
        message: "Submit it for review when you're happy with it.",
      });
    } catch (err) {
      notify.error({
        title: "Could not choose this version",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setChoosing(null);
    }
  }

  // Un-choose a version that hasn't been submitted yet (the server refuses once it is in review).
  async function handleUnchoose(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setChoosing(versionNumber);
    try {
      const updated = await api.chooseVersion(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Version ${versionNumber} un-chosen.`);
    } catch (err) {
      notify.error({
        title: "Could not un-choose this version",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setChoosing(null);
    }
  }

  // Send the chosen version to Marketing, then the Director. Nothing is posted by this.
  async function handleSubmit(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setChoosing(versionNumber);
    try {
      const updated = await api.submitForReview(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Version ${versionNumber} submitted for Marketing review.`);
      notify.success({
        title: "Submitted for review",
        message: `Version ${versionNumber} is with Marketing now. The Director reviews it after Marketing approves.`,
      });
    } catch (err) {
      notify.error({
        title: "Could not submit this version",
        message: err instanceof ApiError ? err.message : "Please try again.",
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
    notify.loading({
      id: notifId,
      title: "Generating a new version...",
      message: "Feel free to keep working - this runs in the background.",
    });
    try {
      const updated = await api.regenerateVersion(token, detail.id, platform, versionNumber);
      setDetail(updated);
      const newest = updated.platforms.find((p) => p.platform === platform)?.versions.at(-1);
      setLiveMessage(`New version ${newest?.version_number ?? ""} generated.`);
      notify.update({
        id: notifId,
        tone: "success",
        autoClose: 6000,
        title: "New version generated",
        message: `Added as version ${newest?.version_number ?? "?"} - the original was kept.`,
      });
    } catch (err) {
      notify.update({
        id: notifId,
        tone: "danger",
        autoClose: false,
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
    notify.loading({
      id: notifId,
      title: "Generating image...",
      message: "Feel free to keep working - this runs in the background.",
    });
    try {
      const updated = await api.generateImage(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Image generated for version ${versionNumber}.`);
      notify.update({
        id: notifId,
        tone: "success",
        autoClose: 6000,
        title: "Image generated",
        message: `Version ${versionNumber} now has an image.`,
      });
    } catch (err) {
      notify.update({
        id: notifId,
        tone: "danger",
        autoClose: false,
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
    notify.loading({
      id: notifId,
      title: "Saving your edit...",
      message: regenerateImage
        ? "Applying your changes and generating a new image. Feel free to keep working."
        : "Applying your changes. Feel free to keep working.",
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
        notify.update({
          id: notifId,
          tone: "success",
          autoClose: 6000,
          title: "Edit saved",
          message: `Added as version ${newest?.version_number ?? "?"}.`,
        });
      })
      .catch((err) => {
        notify.update({
          id: notifId,
          tone: "danger",
          autoClose: false,
          title: "Could not save this edit",
          message: err instanceof ApiError ? err.message : "Please try again.",
        });
      });
  }

  // Hashtag-only change kept on the same version (no new version, image stays).
  function handleSaveHashtags(hashtags: string[]) {
    if (!token || !detail || !editingVersion) return;
    const { platform, version } = editingVersion;
    setEditingVersion(null);

    const notifId = `edit-hashtags-${Date.now()}`;
    notify.loading({ id: notifId, title: "Saving hashtags...", message: `Updating version ${version.version_number}.` });

    api
      .updateVersionHashtags(token, detail.id, platform, version.version_number, hashtags)
      .then((updated) => {
        setDetail(updated);
        setLiveMessage(`Version ${version.version_number} hashtags updated.`);
        notify.update({
          id: notifId,
          tone: "success",
          autoClose: 5000,
          title: "Hashtags saved",
          message: `Version ${version.version_number} updated. Its image is unchanged.`,
        });
      })
      .catch((err) => {
        notify.update({
          id: notifId,
          tone: "danger",
          autoClose: false,
          title: "Could not save the hashtags",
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
      notify.neutral({
        title: "Version deleted",
        message: `Version ${versionNumber} was removed.`,
      });
      setConfirmDeleteVersion(null);
    } catch (err) {
      notify.error({
        title: "Could not delete this version",
        message: err instanceof ApiError ? err.message : "Please try again.",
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

  // Turning Compare on opens every version of the platform, so the highlighted
  // hook and closing line are visible without clicking "see more" on each.
  function handleCompareChange(on: boolean) {
    setCompareMode(on);
    if (on && detail) {
      const pp = detail.platforms.find((p) => p.platform === activeTab) ?? detail.platforms[0];
      if (pp) setExpanded(new Set(pp.versions.map((v) => v.version_number)));
    }
  }

  function focusCard(versionNumbers: number[], currentIndex: number, delta: number) {
    const nextIndex = Math.max(0, Math.min(versionNumbers.length - 1, currentIndex + delta));
    cardRefs.current[versionNumbers[nextIndex]]?.focus();
  }

  let body;
  if (loading) {
    body = (
      <div className="ui-version-grid" data-count={3} aria-busy="true" aria-label="Versions (loading)">
        {Array.from({ length: 3 }).map((_, i) => (
          <VersionCardSkeleton key={i} />
        ))}
      </div>
    );
  } else if (!detail) {
    body = (
      <EmptyPanel
        card
        icon={IconMoodEmpty}
        title="This post doesn't exist or was deleted."
        action={
          <Button
            variant="default"
            leftSection={<IconArrowLeft size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => navigate("/content")}
          >
            Back to Content
          </Button>
        }
      />
    );
  } else if (detail.platforms.length === 0) {
    body = <EmptyPanel card icon={IconFileText} title="This post has no versions yet." />;
  } else {
    body = (
      <Tabs value={activeTab} onChange={setActiveTab}>
        <div className="ui-view-bar">
          <Tabs.List className="ui-view-bar-tabs">
            {detail.platforms.map((pp) => {
              const PlatformIcon = PLATFORM_ICON[pp.platform] ?? IconWorld;
              return (
                <Tabs.Tab
                  key={pp.platform}
                  value={pp.platform}
                  leftSection={<PlatformIcon size={18} stroke={1.75} aria-hidden="true" />}
                >
                  <span className="ui-view-tab-label">
                    {pp.platform}
                    <StatusChip kind="post" value={pp.status} withIcon={false} />
                    <span className="ui-view-tab-count">
                      {pp.versions.length} {pp.versions.length === 1 ? "version" : "versions"}
                    </span>
                  </span>
                </Tabs.Tab>
              );
            })}
          </Tabs.List>

          <div className="ui-view-bar-controls">
            <div className="ui-view-control" role="group" aria-label="Preview width">
              <span className="ui-view-control-label" aria-hidden="true">
                Preview
              </span>
              <SegmentedControl
                value={device}
                onChange={(v) => setDevice(v as "desktop" | "mobile")}
                data={[
                  {
                    value: "desktop",
                    label: (
                      <span className="ui-segment-label">
                        <IconDeviceDesktop size={16} stroke={1.75} aria-hidden="true" />
                        Desktop
                      </span>
                    ),
                  },
                  {
                    value: "mobile",
                    label: (
                      <span className="ui-segment-label">
                        <IconDeviceMobile size={16} stroke={1.75} aria-hidden="true" />
                        Mobile
                      </span>
                    ),
                  },
                ]}
              />
              <span className="ui-view-fold">"see more" after {foldChars} characters</span>
            </div>
            <span className="ui-view-bar-sep" aria-hidden="true" />
            <Tooltip label="Opens every version and highlights its opening hook and closing line" multiline w={240}>
              <span>
                <Switch
                  label="Compare"
                  checked={compareMode}
                  onChange={(e) => handleCompareChange(e.currentTarget.checked)}
                />
              </span>
            </Tooltip>
          </div>
        </div>

        {detail.platforms.map((pp) => {
          const versionNumbers = pp.versions.map((v) => v.version_number);
          return (
            <Tabs.Panel key={pp.platform} value={pp.platform} pt={14}>
              <ReviewPanel platform={pp} />
              {pp.versions.length === 0 ? (
                <EmptyPanel card icon={IconFileText} title="This post has no versions yet." />
              ) : (
                <div className="ui-version-grid" data-count={Math.min(pp.versions.length, 3)}>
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
                      postStatus={pp.status}
                      pendingStage={pp.pending_stage}
                      onChoose={() => handleChoose(pp.platform, v.version_number)}
                      onUnchoose={() => handleUnchoose(pp.platform, v.version_number)}
                      onSubmit={() => handleSubmit(pp.platform, v.version_number)}
                      onRegenerate={() => handleRegenerate(pp.platform, v.version_number)}
                      onGenerateImage={() => handleGenerateImage(pp.platform, v.version_number)}
                      onEdit={() => setEditingVersion({ platform: pp.platform, version: v })}
                      onDelete={() => setConfirmDeleteVersion({ platform: pp.platform, versionNumber: v.version_number })}
                      onImageClick={() => v.image_url && setLightboxImage(api.imageUrl(v.image_url))}
                      cardRef={(el) => {
                        cardRefs.current[v.version_number] = el;
                      }}
                      onArrowNav={(delta) => focusCard(versionNumbers, idx, delta)}
                    />
                  ))}
                </div>
              )}
            </Tabs.Panel>
          );
        })}
      </Tabs>
    );
  }

  return (
    <>
      <div className="sr-only" aria-live="polite">
        {liveMessage}
      </div>

      <PageHeader
        back={{ label: "Back to Content", onClick: () => navigate("/content") }}
        icon={IconFileText}
        eyebrow="Content"
        title={detail?.topic_name ?? (loading ? "Loading post…" : "Review versions")}
        description={detail?.topic_caption ?? undefined}
        meta={
          updatedAt ? (
            <FreshnessIndicator state="fresh">Updated {formatTime(updatedAt, { seconds: true })}</FreshnessIndicator>
          ) : undefined
        }
      />

      <PageBody>{body}</PageBody>

      <ImageLightbox src={lightboxImage} onClose={() => setLightboxImage(null)} />

      <EditVersionModal
        opened={!!editingVersion}
        onClose={() => setEditingVersion(null)}
        version={editingVersion?.version ?? null}
        submitting={false}
        postId={detail?.id ?? 0}
        platform={editingVersion?.platform}
        onManualSubmit={handleManualEdit}
        onSaveInPlace={handleSaveHashtags}
      />

      <ConfirmDialog
        opened={confirmDeleteVersion !== null}
        title="Delete version"
        confirmLabel="Delete version"
        danger
        loading={deletingVersion !== null}
        onClose={() => deletingVersion === null && setConfirmDeleteVersion(null)}
        onConfirm={() =>
          confirmDeleteVersion && handleDeleteVersion(confirmDeleteVersion.platform, confirmDeleteVersion.versionNumber)
        }
      >
        Delete version {confirmDeleteVersion?.versionNumber}? This can't be undone.
      </ConfirmDialog>
    </>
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
  postStatus,
  pendingStage,
  onChoose,
  onUnchoose,
  onSubmit,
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
  /** The post's status on this platform: decides what the version's main button does. */
  postStatus: string;
  pendingStage: "marketing" | "director" | null;
  onChoose: () => void;
  onUnchoose: () => void;
  onSubmit: () => void;
  onRegenerate: () => void;
  onGenerateImage: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onImageClick: () => void;
  cardRef: (el: HTMLElement | null) => void;
  onArrowNav: (delta: number) => void;
}) {
  const { body, link } = splitCaptionAndLink(version.caption);
  const charCount = version.caption.length;
  const needsAttention =
    version.grounding_warning || version.validation_warnings.length > 0 || version.missing_info.length > 0;
  const fits = hookFits(body, foldChars);
  const status = versionStatusValue(version);
  // Choosing is open only while the post is still with its creator (Drafting / Awaiting approval).
  const postIsWithCreator = postStatus === "Drafting" || postStatus === "Awaiting approval";
  const canChoose = !version.is_chosen && !version.pending_approval && postIsWithCreator;
  const busy = regenerating || generatingImage;

  // Only when the card itself has focus, so Enter/arrows on a button inside keep their own meaning.
  function handleKeyDown(e: KeyboardEvent<HTMLElement>) {
    if (e.target !== e.currentTarget) return;
    if (e.key === "ArrowRight") {
      e.preventDefault();
      onArrowNav(1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      onArrowNav(-1);
    } else if (e.key === "Enter" && canChoose && !choosing) {
      e.preventDefault();
      onChoose();
    }
  }

  let primary;
  if (version.is_approved) {
    primary = (
      <span className="ui-version-primary">
        <Button
          size="md"
          fullWidth
          disabled
          className="ui-version-chosen"
          leftSection={<IconCircleCheck size={18} stroke={1.75} aria-hidden="true" />}
        >
          Approved
        </Button>
      </span>
    );
  } else if (version.pending_approval) {
    primary = (
      <Tooltip label={`Waiting for the ${pendingStage === "director" ? "Director" : "Marketing"} review`}>
        <span className="ui-version-primary">
          <Button
            size="md"
            fullWidth
            disabled
            leftSection={<IconHourglassHigh size={18} stroke={1.75} aria-hidden="true" />}
          >
            In {pendingStage === "director" ? "Director" : "Marketing"} review
          </Button>
        </span>
      </Tooltip>
    );
  } else if (version.is_chosen) {
    primary = (
      <div className="ui-version-primary ui-version-primary-stack">
        <Button
          size="md"
          fullWidth
          loading={choosing}
          leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />}
          onClick={onSubmit}
        >
          Submit for review
        </Button>
        <button type="button" className="ui-version-subaction" disabled={choosing} onClick={onUnchoose}>
          Un-choose this version
        </button>
      </div>
    );
  } else if (postIsWithCreator) {
    primary = (
      <Button size="md" className="ui-version-primary" loading={choosing} onClick={onChoose}>
        Request For Approval
      </Button>
    );
  } else {
    primary = (
      <Tooltip label="This post is already in review or approved. A reviewer has to send it back to change the choice.">
        <span className="ui-version-primary">
          <Button size="md" fullWidth disabled>
            Request For Approval
          </Button>
        </span>
      </Tooltip>
    );
  }

  return (
    <article
      ref={cardRef}
      className="ui-version-card"
      data-status={status}
      tabIndex={0}
      aria-label={`Version ${version.version_number}${version.is_approved ? ", approved" : version.pending_approval ? ", in review" : version.is_chosen ? ", chosen" : ""}`}
      onKeyDown={handleKeyDown}
    >
      <div className="ui-version-card-head">
        <h3 className="ui-version-card-title">Version {version.version_number}</h3>
        {busy ? (
          <StatusChip tone="info" label={regenerating ? "Regenerating…" : "Generating image…"} />
        ) : (
          <StatusChip kind="version" value={status} />
        )}
        <span className="ui-version-card-chars">{charCount.toLocaleString("en-IN")} characters</span>
      </div>

      <div className="ui-version-card-body">
        {needsAttention && (
          <Notice
            tone="warning"
            title="Needs a look"
            details={
              <ul className="ui-notice-list">
                {version.grounding_warning && (
                  <li>
                    <strong>Unverified claim(s):</strong> these snippets weren't found in the source material:{" "}
                    {version.unsupported_snippets.join("; ")}
                  </li>
                )}
                {version.validation_warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
                {version.missing_info.length > 0 && <li>Needs: {version.missing_info.join(" ")}</li>}
              </ul>
            }
          >
            {null}
          </Notice>
        )}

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

        <div className="ui-version-meta">
          <StatusChip kind="hook" value={hookStatusValue(fits)} />
          {version.image_brief && (
            <Tooltip label={version.image_brief} multiline w={300}>
              <p className="ui-version-brief" tabIndex={0}>
                <strong>Image brief:</strong> {version.image_brief}
              </p>
            </Tooltip>
          )}
        </div>

        <ImageContent layout={version.layout} graphic={version.graphic} visualDirection={version.visual_direction} />

        {version.post_description && (
          <p className="ui-version-angle">
            <span className="ui-version-angle-label">About this version</span>
            {version.post_description}
          </p>
        )}
      </div>

      <div className="ui-version-card-footer">
        {primary}
        <Tooltip label="Edit this version (adds a new version)">
          <Button
            size="md"
            variant="default"
            leftSection={<IconEdit size={18} stroke={1.75} aria-hidden="true" />}
            onClick={onEdit}
          >
            Edit
          </Button>
        </Tooltip>
        <CopyCaptionButton value={version.caption} />
        <Menu position="bottom-end" width={260}>
          <Menu.Target>
            <IconButton label="More actions" noTooltip loading={busy || deleting}>
              <IconDots size={18} stroke={1.75} aria-hidden="true" />
            </IconButton>
          </Menu.Target>
          <Menu.Dropdown>
            <Menu.Item
              leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
              disabled={regenerating}
              onClick={onRegenerate}
            >
              {regenerating ? "Regenerating…" : "Regenerate"}
              <span className="ui-menu-hint">Adds a new version, keeps this one</span>
            </Menu.Item>
            <Menu.Item
              leftSection={<IconPhoto size={16} stroke={1.75} aria-hidden="true" />}
              disabled={generatingImage}
              onClick={onGenerateImage}
            >
              {generatingImage ? "Generating image…" : version.image_url ? "Regenerate image" : "Generate image"}
            </Menu.Item>
            <Menu.Item leftSection={<IconWand size={16} stroke={1.75} aria-hidden="true" />} disabled>
              Enhance
              <span className="ui-menu-hint">Coming soon</span>
            </Menu.Item>
            <Menu.Divider />
            <Menu.Item
              data-danger
              leftSection={<IconTrash size={16} stroke={1.75} aria-hidden="true" />}
              disabled={!canDelete}
              onClick={onDelete}
            >
              Delete version
              {!canDelete && <span className="ui-menu-hint">Can't delete the only version</span>}
            </Menu.Item>
          </Menu.Dropdown>
        </Menu>
      </div>
    </article>
  );
}

// Same shape as a VersionCard while the post loads.
function VersionCardSkeleton() {
  return (
    <div className="ui-version-card" aria-hidden="true">
      <div className="ui-version-card-head">
        <span className="ui-sk ui-sk-text ui-version-card-title">Version 1</span>
        <span className="ui-sk ui-sk-text">Pending approval</span>
      </div>
      <div className="ui-version-card-body">
        <div className="ui-li-post">
          <div className="ui-li-author">
            <span className="ui-sk ui-avatar" />
            <span className="ui-sk ui-sk-text">Dynatech Consultancy · Company page</span>
          </div>
          <p className="ui-li-body">
            <span className="ui-sk ui-sk-text">
              A first paragraph of the post that runs a couple of lines long before the fold, about this much text.
            </span>
          </p>
          <span className="ui-sk ui-sk-block" />
        </div>
        <span className="ui-sk ui-sk-text">Hook fits · Image brief</span>
      </div>
      <div className="ui-version-card-footer">
        <span className="ui-sk ui-sk-button ui-version-primary">Request For Approval</span>
        <span className="ui-sk ui-sk-button">Edit</span>
      </div>
    </div>
  );
}
