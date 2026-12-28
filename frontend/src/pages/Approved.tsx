import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@mantine/core";
import {
  IconBrandLinkedin,
  IconCalendarEvent,
  IconCalendarOff,
  IconCircleCheck,
  IconExternalLink,
  IconFilterOff,
  IconLinkOff,
  IconMoodEmpty,
  IconPlayerPlayFilled,
  IconRefresh,
  IconSend,
  IconWorld,
  type Icon,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { formatDate, formatDateTime, formatDuration, formatTime } from "../lib/format";
import { isDueVideo } from "../lib/savedVideos";
import { canRemoveFromLinkedIn } from "../lib/status";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import ImageLightbox from "../components/ImageLightbox";
import { PostNowDialog } from "../components/PostNowDialog";
import { ScheduleDialog } from "../components/ScheduleDialog";
import { VideoPoster } from "../components/VideoPoster";
import { useSavedVideoDialogs } from "../components/useSavedVideoDialogs";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { SectionCard } from "../components/ui/SectionCard";
import { SearchField } from "../components/ui/SearchField";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { FreshnessIndicator } from "../components/ui/FreshnessIndicator";
import { StatusChip } from "../components/ui/StatusChip";
import { Chip } from "../components/ui/Chip";
import { ImageFrame } from "../components/ui/ImageFrame";
import { CopyCaptionButton } from "../components/ui/CopyCaptionButton";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { IconButton } from "../components/ui/IconButton";

const PLATFORM_ICON: Record<string, Icon> = { LinkedIn: IconBrandLinkedin };
const POLL_MS = 20_000;
const ALL = "all";
const FILTERS = [
  { value: ALL, label: "All" },
  { value: "Ready to post", label: "Ready to post" },
  { value: "Scheduled", label: "Scheduled" },
  { value: "Posted", label: "Posted" },
];

// A saved video's stage as the post statuses this page filters by.
const VIDEO_STATUS: Record<string, string> = { ready_to_post: "Ready to post", scheduled: "Scheduled", posted: "Posted" };

type LoadResult = {
  items: api.SelectedContentItem[] | null;
  videos: api.ApprovedVideo[] | null;
  error: string | null;
};

// Approved posts and approved saved videos, read together.
async function fetchApproved(token: string | null): Promise<LoadResult> {
  try {
    const [items, videos] = await Promise.all([
      api.listSelectedContent("IT"),
      token ? api.listApprovedVideos(token, "IT") : Promise.resolve([]),
    ]);
    return { items, videos, error: null };
  } catch (err) {
    return { items: null, videos: null, error: err instanceof ApiError ? err.message : "Failed to load approved posts." };
  }
}

// Both as the browser kept them, at the older one's time; null unless it has both.
function peekApproved() {
  const items = api.peekSelectedContent("IT");
  const videos = api.peekApprovedVideos("IT");
  if (!items || !videos) return null;
  return { items: items.data, videos: videos.data, at: items.at < videos.at ? items.at : videos.at };
}

// One card on the page: an approved post (image and caption) or an approved saved video, newest approval first.
type Entry =
  | { kind: "post"; key: string; status: string; at: number; post: api.SelectedContentItem }
  | { kind: "video"; key: string; status: string; at: number; video: api.ApprovedVideo };

const timeOf = (iso: string | null | undefined) => (iso ? new Date(iso).getTime() : 0);

const fullText = (item: api.SelectedContentItem) =>
  [item.caption, item.hashtags.join(" ")].filter(Boolean).join("\n\n");

// While LinkedIn can't publish (or its token expires soon), everyone sees why at the top of the page.
function linkedinNotice(status: api.LinkedInStatus | null) {
  if (!status || !status.configured || status.state === "ready" || !status.message) return null;
  const soon = status.state === "expires_soon";
  return (
    <Notice
      tone={soon || status.state === "unreachable" ? "warning" : "error"}
      title={soon ? "The LinkedIn token expires soon" : "Publishing on LinkedIn is off"}
    >
      {status.message}
    </Notice>
  );
}

export default function Approved() {
  const { token, user } = useAuth();
  const mayRemove = canRemoveFromLinkedIn(user?.role);
  const [linkedin, setLinkedin] = useState<api.LinkedInStatus | null>(null);
  // The browser's copy shows at once, with the time it was read; the effect below always asks the server.
  const [copy] = useState(peekApproved);
  const [items, setItems] = useState(copy?.items ?? null);
  const [videos, setVideos] = useState(copy?.videos ?? null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState(copy?.at ?? null);
  const [now, setNow] = useState(() => Date.now());

  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState(ALL);
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);

  const [postNowId, setPostNowId] = useState<number | null>(null);
  const [scheduling, setScheduling] = useState<api.SelectedContentItem | null>(null);
  const [cancelling, setCancelling] = useState<api.SelectedContentItem | null>(null);
  const [removing, setRemoving] = useState<api.SelectedContentItem | null>(null);
  const [busy, setBusy] = useState(false);

  const applyLoaded = useCallback((result: LoadResult, silent: boolean) => {
    if (result.error) {
      if (!silent) notify.error({ title: "Could not load approved posts", message: result.error });
      setLoadError(result.error);
    } else {
      setItems(result.items);
      setVideos(result.videos);
      setLoadError(null);
      setUpdatedAt(new Date());
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    let cancelled = false;
    const run = (silent: boolean) =>
      fetchApproved(token).then((result) => {
        if (!cancelled) {
          applyLoaded(result, silent);
          setNow(Date.now());
        }
      });
    run(false);
    const interval = setInterval(() => run(true), POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [applyLoaded, token]);

  // Whether the app can publish on LinkedIn now, and as whom.
  const loadLinkedin = useCallback(() => {
    if (!token) return;
    api.linkedinStatus(token).then(setLinkedin, () => setLinkedin(null));
  }, [token]);
  useEffect(() => loadLinkedin(), [loadLinkedin]);

  // A video scheduled, its schedule removed or posted from the dialogs: shown in place until the next read.
  const showFreshVideos = useCallback((fresh: api.VideoItem[]) => {
    setVideos((list) =>
      list
        ? list.map((v) => {
            const f = fresh.find((x) => x.id === v.id);
            return f?.saved ? { ...v, ...f, saved: f.saved } : v;
          })
        : list,
    );
  }, []);
  const videoDialogs = useSavedVideoDialogs(token, showFreshVideos);

  function reload() {
    setLoading(true);
    loadLinkedin();
    fetchApproved(token).then((result) => {
      applyLoaded(result, false);
      setNow(Date.now());
    });
  }

  const all = useMemo<Entry[]>(
    () =>
      [
        ...(items ?? []).map(
          (post): Entry => ({ kind: "post", key: `post-${post.id}`, status: post.status, at: timeOf(post.chosen_at), post }),
        ),
        ...(videos ?? []).map(
          (video): Entry => ({
            kind: "video",
            key: `video-${video.saved.id}`,
            status: VIDEO_STATUS[video.saved.review_stage] ?? "Ready to post",
            at: timeOf(video.approval.approved_at),
            video,
          }),
        ),
      ].sort((a, b) => b.at - a.at),
    [items, videos],
  );
  const counts = useMemo(() => {
    const c: Record<string, number> = { [ALL]: all.length };
    for (const i of all) c[i.status] = (c[i.status] ?? 0) + 1;
    return c;
  }, [all]);
  const q = query.trim().toLowerCase();
  const visible = all.filter((e) => {
    if (filter !== ALL && e.status !== filter) return false;
    const text = e.kind === "post" ? `${e.post.topic_name ?? ""} ${e.post.caption}` : `${e.video.title} ${e.video.approval.caption}`;
    return !q || text.toLowerCase().includes(q);
  });
  const showSkeleton = loading && items === null;

  function openPostNow(item: api.SelectedContentItem) {
    setPostNowId(item.id);
  }
  const postNowItem = postNowId === null ? null : items?.find((i) => i.id === postNowId) ?? null;
  // A schedule set now publishes itself at its time (the server decides the same from the settings).
  const autoPublish = linkedin?.can_post === true;
  const where =
    linkedin?.target === "page"
      ? "the company page"
      : linkedin?.author_name
        ? `${linkedin.author_name}'s LinkedIn profile`
        : "the LinkedIn profile";

  function openSchedule(item: api.SelectedContentItem) {
    setScheduling(item);
  }

  async function handleSchedule(whenIst: string) {
    if (!token || !scheduling) return;
    setBusy(true);
    try {
      await api.schedulePost(token, scheduling.post_id, scheduling.platform ?? "LinkedIn", whenIst);
      notify.success({
        title: "Scheduled",
        message: autoPublish
          ? `It will be posted on LinkedIn at ${whenIst.replace(" ", ", ")} IST.`
          : `You'll get a reminder at ${whenIst.replace(" ", ", ")} IST.`,
      });
      setScheduling(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Could not schedule this post",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelSchedule() {
    if (!token || !cancelling) return;
    setBusy(true);
    try {
      await api.unschedulePost(token, cancelling.post_id, cancelling.platform ?? "LinkedIn");
      notify.neutral({ title: "Schedule removed", message: "The post is ready to post again." });
      setCancelling(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Could not remove the schedule",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleRemove() {
    if (!token || !removing) return;
    setBusy(true);
    try {
      const result = await api.removeFromLinkedIn(token, removing.post_id, !removing.removable_on_linkedin);
      const topic = removing.topic_name ?? "The post";
      if (result.state === "removed") {
        notify.success({ title: "Removed from LinkedIn", message: `"${topic}" is back in Ready to post.` });
      } else {
        notify.neutral({
          title: "Moved back to Ready to post",
          message: `Delete "${topic}" on LinkedIn yourself if it's still there.`,
        });
      }
      setRemoving(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Couldn't remove it from LinkedIn",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  let content;
  if (showSkeleton) {
    content = (
      <div className="ui-approved-grid" aria-busy="true">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="ui-asset-card" aria-hidden="true">
            <div className="ui-asset-preview" />
            <div className="ui-asset-body">
              <p className="ui-asset-name">
                <span className="ui-sk ui-sk-text">Enterprise voice agents with Microsoft Foundry</span>
              </p>
              <span className="ui-sk ui-sk-text">A caption that describes the post in a couple of lines.</span>
            </div>
            <div className="ui-asset-foot">
              <span className="ui-sk ui-sk-text">Approved 1 Dec 2026</span>
            </div>
          </div>
        ))}
      </div>
    );
  } else if (loadError && items === null) {
    content = (
      <Notice
        tone="error"
        action={
          <Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />} onClick={reload}>
            Retry
          </Button>
        }
      >
        Couldn't load approved posts. {loadError}
      </Notice>
    );
  } else if (all.length === 0) {
    content = (
      <EmptyPanel
        compact
        icon={IconMoodEmpty}
        title="Nothing is approved yet."
        description="Posts and saved videos show up here once the Director approves them. Then anyone can post them or schedule them."
      />
    );
  } else if (visible.length === 0) {
    content = (
      <EmptyPanel
        compact
        icon={IconFilterOff}
        title="No posts match."
        description="Try another word or status."
        action={
          <Button
            variant="default"
            onClick={() => {
              setQuery("");
              setFilter(ALL);
            }}
          >
            Show all posts
          </Button>
        }
      />
    );
  } else {
    content = (
      <div className="ui-approved-grid">
        {visible.map((entry) => {
          if (entry.kind === "video") {
            const video = entry.video;
            return (
              <ApprovedVideoCard
                key={entry.key}
                video={video}
                status={entry.status}
                now={now}
                onPreview={() => videoDialogs.openPreview(video)}
                onSchedule={() => videoDialogs.openSchedule(video)}
                onUnschedule={() => videoDialogs.openUnschedule(video)}
                onPost={() => videoDialogs.openPost(video)}
                onRemove={videoDialogs.mayRemove ? () => videoDialogs.openRemove(video) : undefined}
              />
            );
          }
          const item = entry.post;
          const PlatformIcon = PLATFORM_ICON[item.platform ?? ""] ?? IconWorld;
          const due = item.status === "Scheduled" && item.scheduled_for !== null && new Date(item.scheduled_for).getTime() <= now;
          const tryState = item.status === "Posted" ? null : item.publish_attempt?.state;
          return (
            <article key={entry.key} className="ui-approved-card" aria-label={`${item.topic_name ?? "Post"}, ${item.status}`}>
              <ImageFrame
                src={item.image_url ? api.imageUrl(item.image_url) : null}
                alt={item.topic_name ?? "Post image"}
                placeholderText={item.image_text}
                onOpen={item.image_url ? () => setLightboxSrc(api.imageUrl(item.image_url!)) : undefined}
              />
              <div className="ui-approved-body">
                <div className="ui-approved-top">
                  <StatusChip kind="post" value={item.status} />
                  {due && <StatusChip tone="danger" label="Due now" withIcon={false} />}
                  {tryState === "Unknown" && <StatusChip tone="warning" label="Check LinkedIn" />}
                  {tryState === "Sending" && <StatusChip tone="info" label="Publishing…" />}
                  <span className="ui-platform">
                    <PlatformIcon size={16} stroke={1.75} aria-hidden="true" />
                    {item.platform}
                  </span>
                  <Chip>v{item.version_number}</Chip>
                </div>
                <h3 className="ui-approved-title">{item.topic_name ?? "(topic removed)"}</h3>
                <p className="ui-approved-caption">{item.caption}</p>
                {item.hashtags.length > 0 && <p className="ui-approved-tags">{item.hashtags.join(" ")}</p>}
                <p className="ui-approved-meta">
                  {item.status === "Scheduled" && item.scheduled_for
                    ? `Scheduled for ${formatDateTime(item.scheduled_for)} · ${item.auto_publish ? "posts by itself" : "reminder"}`
                    : item.status === "Posted" && item.posted_at
                      ? `Posted ${formatDateTime(item.posted_at)}`
                      : `Approved ${formatDate(item.chosen_at)}`}
                  {item.chosen_by ? ` · created by ${item.chosen_by}` : ""}
                </p>
              </div>
              <div className="ui-approved-foot">
                <div className="ui-approved-tools">
                  <CopyCaptionButton value={fullText(item)} label="Copy caption and hashtags" />
                  {item.status === "Scheduled" && (
                    <IconButton label="Cancel schedule" onClick={() => setCancelling(item)}>
                      <IconCalendarOff size={18} stroke={1.75} aria-hidden="true" />
                    </IconButton>
                  )}
                </div>
                <div className="ui-approved-actions">
                  {item.status === "Posted" ? (
                    <>
                      {mayRemove && (
                        <Button
                          variant="danger"
                          size="sm"
                          leftSection={<IconLinkOff size={18} stroke={1.75} aria-hidden="true" />}
                          onClick={() => setRemoving(item)}
                        >
                          {item.removable_on_linkedin ? "Remove from LinkedIn" : "Move back"}
                        </Button>
                      )}
                      {item.post_url && (
                        <Button
                          component="a"
                          href={item.post_url}
                          target="_blank"
                          rel="noreferrer"
                          variant="default"
                          size="sm"
                          leftSection={<IconExternalLink size={18} stroke={1.75} aria-hidden="true" />}
                        >
                          View post
                        </Button>
                      )}
                    </>
                  ) : (
                    <>
                      <Button
                        variant="default"
                        size="sm"
                        leftSection={<IconCalendarEvent size={18} stroke={1.75} aria-hidden="true" />}
                        onClick={() => openSchedule(item)}
                      >
                        {item.status === "Scheduled" ? "Change time" : "Schedule"}
                      </Button>
                      <Button size="sm" leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />} onClick={() => openPostNow(item)}>
                        Post now
                      </Button>
                    </>
                  )}
                </div>
              </div>
            </article>
          );
        })}
      </div>
    );
  }

  return (
    <>
      <PageHeader
        icon={IconCircleCheck}
        eyebrow="Review"
        title="Approved"
        description="Posts and videos the Director approved. Publish them on LinkedIn from here, schedule them to post by themselves, or post them by hand and confirm it."
        meta={
          <FreshnessIndicator state={updatedAt ? "fresh" : "none"} loading={showSkeleton}>
            {updatedAt ? `Updated ${formatTime(updatedAt, { seconds: true })}` : "Not loaded yet"}
          </FreshnessIndicator>
        }
        refresh={{ label: "Refresh approved posts", onClick: reload, loading }}
      />
      <PageBody>
        {linkedinNotice(linkedin)}
        <SectionCard
          title="Approved posts and videos"
          count={showSkeleton ? undefined : all.length}
          caption="Post now publishes a post or video on LinkedIn from the app once you confirm (a video takes a few minutes to upload), or walks you through posting it by hand. Scheduled ones publish themselves at their IST time. A Marketing Head, Director or Admin can take a posted one off LinkedIn again."
          busy={loading}
          actions={<SearchField value={query} onChange={setQuery} placeholder="Search posts and videos" />}
        >
          {!showSkeleton && all.length > 0 && (
            <div className="ui-assets-filters">
              <ChoiceBar
                variant="pills"
                showCheck={false}
                label="Filter posts by status"
                value={filter}
                onChange={setFilter}
                options={FILTERS.map((f) => ({
                  value: f.value,
                  ariaLabel: `${f.label}, ${counts[f.value] ?? 0}`,
                  label: (
                    <>
                      <span className="ui-choice-count" aria-hidden="true">
                        {counts[f.value] ?? 0}
                      </span>
                      {f.label}
                    </>
                  ),
                }))}
              />
            </div>
          )}
          {content}
        </SectionCard>
      </PageBody>

      <ImageLightbox src={lightboxSrc} onClose={() => setLightboxSrc(null)} />
      {videoDialogs.dialogs}

      {postNowItem && (
        <PostNowDialog
          key={postNowItem.id}
          item={postNowItem}
          token={token}
          linkedin={linkedin}
          onClose={() => setPostNowId(null)}
          onChanged={reload}
        />
      )}

      <ScheduleDialog
        opened={scheduling !== null}
        busy={busy}
        onClose={() => setScheduling(null)}
        onSchedule={(whenIst) => void handleSchedule(whenIst)}
        note={
          autoPublish ? (
            <>
              Pick when to publish "{scheduling?.topic_name ?? "this post"}". Times are in IST. At that time the app posts
              it on LinkedIn by itself, as{" "}
              {linkedin?.target === "page" ? "the company page" : (linkedin?.author_name ?? "the profile in backend/.env")}, and you and the post's
              owner are told. If it can't, you both get a reminder instead.
            </>
          ) : (
            <>
              Pick the time you plan to post "{scheduling?.topic_name ?? "this post"}". Times are in IST. You and the
              post's owner get a reminder then.
            </>
          )
        }
      />

      <ConfirmDialog
        opened={cancelling !== null}
        title="Cancel the schedule?"
        confirmLabel="Cancel schedule"
        loading={busy}
        onClose={() => !busy && setCancelling(null)}
        onConfirm={handleCancelSchedule}
      >
        "{cancelling?.topic_name ?? "This post"}" stays approved and goes back to Ready to post. Nothing is deleted.
      </ConfirmDialog>

      <ConfirmDialog
        opened={removing !== null}
        title={removing?.removable_on_linkedin === false ? "Move back to Ready to post?" : "Remove from LinkedIn?"}
        confirmLabel={removing?.removable_on_linkedin === false ? "Move back" : "Remove from LinkedIn"}
        danger
        loading={busy}
        onClose={() => !busy && setRemoving(null)}
        onConfirm={handleRemove}
      >
        {removing?.removable_on_linkedin === false
          ? `The app can't delete "${removing.topic_name ?? "this post"}" on LinkedIn: it was posted by hand, so the app doesn't know which post it is. Delete it on LinkedIn yourself. This only moves it back to Ready to post in the app.`
          : `"${removing?.topic_name ?? "This post"}" is deleted from ${where}, with its likes and comments. In the app it goes back to Ready to post, so it can be posted or scheduled again.`}
      </ConfirmDialog>
    </>
  );
}

// An approved saved video, as an approved post's card: its still (plays in the Preview), the approved caption, and
// Schedule / Post now until it is posted; then View post, and Remove from LinkedIn for those who may.
function ApprovedVideoCard({
  video,
  status,
  now,
  onPreview,
  onSchedule,
  onUnschedule,
  onPost,
  onRemove,
}: {
  video: api.ApprovedVideo;
  /** Ready to post | Scheduled | Posted */
  status: string;
  now: number;
  onPreview: () => void;
  onSchedule: () => void;
  onUnschedule: () => void;
  onPost: () => void;
  /** Remove from LinkedIn (Marketing Head, Director, Admin); left out for everyone else. */
  onRemove?: () => void;
}) {
  const { saved, approval } = video;
  const scheduled = saved.review_stage === "scheduled";
  const posted = saved.review_stage === "posted";
  const tryState = posted ? null : saved.publish_attempt?.state;
  return (
    <article className="ui-approved-card" aria-label={`${video.title}, video, ${status}`}>
      <div className="ui-saved-media">
        <button type="button" className="ui-saved-poster" onClick={onPreview} aria-label={`Preview “${video.title}”`}>
          <VideoPoster url={saved.poster_url} />
          <span className="ui-saved-play" aria-hidden="true">
            <IconPlayerPlayFilled size={22} />
          </span>
        </button>
        <span className="ui-saved-badge ui-saved-badge-length">{formatDuration(video.duration_seconds)}</span>
      </div>
      <div className="ui-approved-body">
        <div className="ui-approved-top">
          <StatusChip kind="post" value={status} />
          {isDueVideo(saved, now) && tryState !== "Sending" && <StatusChip tone="danger" label="Due now" withIcon={false} />}
          {tryState === "Unknown" && <StatusChip tone="warning" label="Check LinkedIn" />}
          {tryState === "Sending" && <StatusChip tone="info" label="Publishing…" />}
          <span className="ui-platform">
            <IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />
            LinkedIn
          </span>
          <Chip>Video</Chip>
        </div>
        <h3 className="ui-approved-title">{video.title}</h3>
        <p className="ui-approved-caption">{approval.caption}</p>
        <p className="ui-approved-meta">
          {scheduled && saved.scheduled_for
            ? `Scheduled for ${formatDateTime(saved.scheduled_for)} · ${saved.auto_publish ? "posts by itself" : "reminder"}`
            : saved.posted_at
              ? `Posted ${formatDateTime(saved.posted_at)}`
              : `Approved ${formatDate(approval.approved_at)}`}
          {saved.saved_by ? ` · saved by ${saved.saved_by}` : ""}
        </p>
      </div>
      <div className="ui-approved-foot">
        <div className="ui-approved-tools">
          <CopyCaptionButton value={approval.caption} label="Copy the approved caption" />
          {scheduled && (
            <IconButton label="Cancel schedule" onClick={onUnschedule}>
              <IconCalendarOff size={18} stroke={1.75} aria-hidden="true" />
            </IconButton>
          )}
        </div>
        <div className="ui-approved-actions">
          {posted ? (
            <>
              {onRemove && (
                <Button
                  variant="danger"
                  size="sm"
                  leftSection={<IconLinkOff size={18} stroke={1.75} aria-hidden="true" />}
                  onClick={onRemove}
                >
                  {saved.removable_on_linkedin ? "Remove from LinkedIn" : "Move back"}
                </Button>
              )}
              {saved.post_url && (
                <Button
                  component="a"
                  href={saved.post_url}
                  target="_blank"
                  rel="noreferrer"
                  variant="default"
                  size="sm"
                  leftSection={<IconExternalLink size={18} stroke={1.75} aria-hidden="true" />}
                >
                  View post
                </Button>
              )}
            </>
          ) : (
            <>
              <Button
                variant="default"
                size="sm"
                leftSection={<IconCalendarEvent size={18} stroke={1.75} aria-hidden="true" />}
                onClick={onSchedule}
              >
                {scheduled ? "Change time" : "Schedule"}
              </Button>
              <Button size="sm" leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />} onClick={onPost}>
                Post now
              </Button>
            </>
          )}
        </div>
      </div>
    </article>
  );
}
