import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button, Menu, SegmentedControl, Switch, Tabs, Tooltip } from "@mantine/core";
import { notify } from "../lib/notify";
import {
  IconArrowLeft,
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
import { VersionPreview, VersionPreviewSkeleton } from "../components/VersionPreview";
import ImageLightbox from "../components/ImageLightbox";
import EditVersionModal from "../components/EditVersionModal";
import { stageLabel, versionStatusValue } from "../lib/status";
import { Notice } from "../components/ui/Notice";
import { formatTime } from "../lib/format";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { FreshnessIndicator } from "../components/ui/FreshnessIndicator";
import { StatusChip } from "../components/ui/StatusChip";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { IconButton } from "../components/ui/IconButton";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { ReviewPanel } from "../components/ReviewPanel";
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

const PLATFORM_ICON: Record<string, Icon> = {
  LinkedIn: IconBrandLinkedin,
};

export default function ContentPostDetail() {
  const { postId } = useParams<{ postId: string }>();
  const navigate = useNavigate();
  const { token } = useAuth();

  // The browser's copy shows at once, with the time it was read, while the effect below asks the server.
  const [copy] = useState(() => api.peekContentPost(Number(postId)));
  const [detail, setDetail] = useState(copy?.data ?? null);
  const [loading, setLoading] = useState(!copy);
  const [config, setConfig] = useState<api.ContentConfig>(FALLBACK_CONFIG);
  const [activeTab, setActiveTab] = useState(copy?.data.platforms[0]?.platform ?? null);

  const [choosing, setChoosing] = useState<number | null>(null);
  const [regenerating, setRegenerating] = useState<number | null>(null);
  const [generatingImage, setGeneratingImage] = useState<number | null>(null);
  const [deletingVersion, setDeletingVersion] = useState<number | null>(null);
  const [confirmDeleteVersion, setConfirmDeleteVersion] = useState<{ platform: string; versionNumber: number } | null>(
    null,
  );
  const [updatedAt, setUpdatedAt] = useState(copy?.at ?? null);
  const [refreshing, setRefreshing] = useState(false);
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

  // "open": skeletons until it lands; "poll": quiet, every 20 s; "refresh": the header button, keeps the
  // versions on screen while it reloads and says so if it fails.
  function load(mode: "open" | "poll" | "refresh" = "open") {
    if (!postId) return;
    if (mode === "open") setLoading(true);
    if (mode === "refresh") setRefreshing(true);
    api
      .getContentPost(Number(postId))
      .then((post) => {
        setDetail(post);
        setUpdatedAt(new Date());
        setActiveTab((prev) => prev ?? post.platforms[0]?.platform ?? null);
        if (mode !== "poll") {
          const count = post.platforms[0]?.versions.length ?? 0;
          setLiveMessage(`Loaded ${count} version${count === 1 ? "" : "s"} for review.`);
        }
      })
      .catch((err) => {
        if (mode !== "poll") {
          // Deleted meanwhile: the browser's copy of it doesn't stay on screen.
          if (err instanceof ApiError && err.status === 404) setDetail(null);
          notify.error({
            title: mode === "refresh" ? "Could not refresh this post" : "Could not open post",
            message: err instanceof ApiError ? err.message : "Failed to load this post.",
          });
        }
      })
      .finally(() => {
        if (mode === "open") setLoading(false);
        if (mode === "refresh") setRefreshing(false);
      });
  }

  useEffect(() => {
    load(detail?.id === Number(postId) ? "refresh" : "open");
    const interval = setInterval(() => load("poll"), 20_000);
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

  // Request a version for approval (any signed-in user). Each version is reviewed on its own, so several versions
  // can be requested; each gets its own card on the Content board. Nothing is sent to anyone until it is submitted.
  async function handleChoose(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setChoosing(versionNumber);
    try {
      const updated = await api.chooseVersion(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Version ${versionNumber} requested for approval.`);
      notify.neutral({
        title: `Version ${versionNumber} requested for approval`,
        message: "Submit it for review when you're happy with it. You can request other versions too.",
      });
    } catch (err) {
      notify.error({
        title: "Could not request this version",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setChoosing(null);
    }
  }

  // Take back the request for a version that hasn't been submitted yet (the server refuses once it is in review).
  async function handleUnchoose(platform: string, versionNumber: number) {
    if (!token || !detail) return;
    setChoosing(versionNumber);
    try {
      const updated = await api.chooseVersion(token, detail.id, platform, versionNumber);
      setDetail(updated);
      setLiveMessage(`Version ${versionNumber} is no longer requested.`);
    } catch (err) {
      notify.error({
        title: "Could not take back the request",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setChoosing(null);
    }
  }

  // Send a requested version to Marketing, then the Director. Nothing is posted by this.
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
                      approvedVersion={pp.approved_version}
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
        refresh={{ label: "Refresh this post", onClick: () => load("refresh"), loading: refreshing || loading }}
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
  approvedVersion,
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
  /** The version of this post the Director approved, if any: for now no other version can be requested then. */
  approvedVersion: number | null;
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
  const charCount = version.caption.length;
  const status = versionStatusValue(version);
  // Each version is reviewed on its own: any version not yet requested can be, while the post has no approved
  // version (for now a post keeps one approved version).
  const canChoose = !version.is_chosen && !version.pending_approval && approvedVersion === null;
  const reviewStage = version.review_stage === "director" ? "Director" : "Marketing";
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
      <Tooltip label={`Waiting for the ${reviewStage} review`}>
        <span className="ui-version-primary">
          <Button
            size="md"
            fullWidth
            disabled
            leftSection={<IconHourglassHigh size={18} stroke={1.75} aria-hidden="true" />}
          >
            In {reviewStage} review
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
          Take back the request
        </button>
      </div>
    );
  } else if (canChoose) {
    primary = (
      <Button size="md" className="ui-version-primary" loading={choosing} onClick={onChoose}>
        Request approval
      </Button>
    );
  } else {
    primary = (
      <Tooltip label={`Version ${approvedVersion} of this post is already approved. For now a post can have one approved version.`} multiline w={260}>
        <span className="ui-version-primary">
          <Button size="md" fullWidth disabled>
            Request approval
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
      aria-label={`Version ${version.version_number}${version.is_approved ? ", approved" : version.pending_approval ? `, in ${reviewStage} review` : version.is_chosen ? ", requested for approval" : ""}`}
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
        {version.changes_requested && (
          <Notice tone="warning" title="Changes requested">
            {version.changes_requested.reviewed_by ?? "A reviewer"} ({stageLabel(version.changes_requested.stage)}) sent this
            version back{version.changes_requested.comment ? <>: “{version.changes_requested.comment}”</> : "."} Edit it
            (that adds a new version) or request it for approval again.
          </Notice>
        )}
        <VersionPreview
          version={version}
          foldChars={foldChars}
          expanded={isExpanded}
          compareMode={compareMode}
          onToggleExpand={onToggleExpand}
          onImageClick={onImageClick}
        />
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
        <VersionPreviewSkeleton />
      </div>
      <div className="ui-version-card-footer">
        <span className="ui-sk ui-sk-button ui-version-primary">Request approval</span>
        <span className="ui-sk ui-sk-button">Edit</span>
      </div>
    </div>
  );
}
