import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Button, Checkbox, Menu } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  IconAlertTriangle,
  IconBrandLinkedin,
  IconBrandYoutube,
  IconCalendarEvent,
  IconCalendarOff,
  IconDots,
  IconDownload,
  IconFilterOff,
  IconMovie,
  IconPlayerPlayFilled,
  IconRefresh,
  IconTrash,
} from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { useAuth } from "../auth/AuthContext";
import { formatDate, formatDateTime, formatDuration, formatFileSize } from "../lib/format";
import { notify } from "../lib/notify";
import { videoStatusValue } from "../lib/status";
import {
  STARTING,
  WAITING,
  isDueVideo,
  isLowQuality,
  isPostableVideo,
  plural,
  qualityLabel,
  savedDetails,
  withVideos,
} from "../lib/savedVideos";
import { useSaveProgress } from "../lib/useSaveProgress";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { SectionCard } from "../components/ui/SectionCard";
import { SearchField } from "../components/ui/SearchField";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { StatusChip } from "../components/ui/StatusChip";
import { IconButton } from "../components/ui/IconButton";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { SelectionBar } from "../components/ui/SelectionBar";
import { PaginationBar } from "../components/ui/PaginationBar";
import { SavingProgress } from "../components/SavingProgress";
import { useSavedVideoDialogs } from "../components/useSavedVideoDialogs";
import { VideoPoster } from "../components/VideoPoster";

const PAGE_SIZE = 12;

type Show = "all" | api.SavedVideoState;
const SHOW_LABELS: Record<Show, string> = {
  all: "All",
  draft: "Draft",
  in_review: "In review",
  ready_to_post: "Ready to post",
  scheduled: "Scheduled",
  posted: "Posted on LinkedIn",
  saving: "Saving",
  failed: "Couldn't save",
};
// Saving and Couldn't save are offered only while there are some (or one is chosen).
const ALWAYS_SHOWN: Show[] = ["all", "draft", "in_review", "ready_to_post", "scheduled", "posted"];

type Summary = api.SavedVideoListResponse["summary"];

// What a saved video is now, for the summary's counts (as the API counts them): its file, then its caption's review.
function stateOf(saved: api.SavedVideo): api.SavedVideoState {
  if (saved.status !== "ready") return saved.status;
  if (saved.review_stage === "marketing_review" || saved.review_stage === "director_review") return "in_review";
  return saved.review_stage;
}

// The summary once one saved video moved from one state to another (Save again), until the list is read again.
function moved(summary: Summary, from: api.SavedVideoState, to: api.SavedVideoState): Summary {
  return from === to ? summary : { ...summary, [from]: Math.max(0, summary[from] - 1), [to]: summary[to] + 1 };
}

// Delete asks first. One video, or the selected ones; each says what goes (the MP4, the posted record) and what stays.
type Deleting = { videos: api.VideoItem[] };

export default function SavedVideos() {
  const { token } = useAuth();
  const [params, setParams] = useSearchParams();
  const [show, setShow] = useState<Show>("all");
  const [search, setSearch] = useState("");
  const [debouncedSearch] = useDebouncedValue(search, 350);
  const [page, setPage] = useState(1);

  const [data, setData] = useState<api.SavedVideoListResponse | null>(null);
  // Which query the current `data` / `loadError` answer; `loading` is derived from it.
  const [answered, setAnswered] = useState<{ key: string; error: string | null } | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [refreshing, setRefreshing] = useState(false); // the header's Refresh button was used and its load is running

  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set()); // saved video ids
  const [deleting, setDeleting] = useState<Deleting | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [savingAgain, setSavingAgain] = useState<api.VideoItem | null>(null); // asked to confirm Save again
  const [startingIds, setStartingIds] = useState<ReadonlySet<number>>(new Set()); // Save again requests on their way

  const showFresh = useCallback((fresh: api.VideoItem[]) => setData((d) => withVideos(d, fresh)), []);
  const { openPreview, openPost, openSchedule, openUnschedule, download, dialogs } = useSavedVideoDialogs(token, showFresh);

  // A notification's link (?open=<saved video id>) opens that video's Preview, wherever it is in the list.
  const openId = Number(params.get("open")) || null;
  useEffect(() => {
    if (!token || openId === null) return;
    let cancelled = false;
    // The link is taken out of the address once handled, so a reload doesn't open the video again.
    const handled = () =>
      setParams(
        (p) => {
          p.delete("open");
          return p;
        },
        { replace: true },
      );
    api
      .lookupVideos(token, [], [openId])
      .then(({ items: found }) => {
        if (cancelled) return;
        handled();
        const video = found.find((v) => v.saved?.id === openId);
        if (video) openPreview(video);
        else notify.warning({ title: "Video not found", message: "This saved video doesn't exist any more." });
      })
      .catch((err) => {
        if (cancelled) return;
        handled();
        notify.error({ title: "Could not open the video", message: err instanceof ApiError ? err.message : "Please try again." });
      });
    return () => {
      cancelled = true;
    };
    // openPreview is the hook's own function (a new one every render); the link is handled once per id.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, openId]);

  const queryKey = [show, debouncedSearch, page, reloadKey].join("|");
  const loading = answered?.key !== queryKey;
  const loadError = answered?.error ?? null;

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    api
      .listSavedVideos(token, {
        state: show === "all" ? undefined : show,
        search: debouncedSearch || undefined,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      })
      .then((res) => {
        if (cancelled) return;
        // Past the last page (the last videos on it were deleted): go back one.
        if (res.items.length === 0 && res.total > 0 && page > 1) {
          setPage(Math.max(1, Math.ceil(res.total / PAGE_SIZE)));
          return;
        }
        setData(res);
        setAnswered({ key: queryKey, error: null });
        setRefreshing(false);
      })
      .catch((err) => {
        if (cancelled) return;
        const message = err instanceof ApiError ? err.message : "Failed to load saved videos.";
        setAnswered({ key: queryKey, error: message });
        setRefreshing(false);
        notify.error({ title: "Could not load saved videos", message });
      });
    return () => {
      cancelled = true;
    };
  }, [token, show, debouncedSearch, page, reloadKey, queryKey]);

  const items = data?.items ?? [];
  const summary = data?.summary ?? null;
  const total = data?.total ?? 0;

  // A save that ended (Save again finished or failed) moves between the filters: read the list and its counts again.
  const reload = useCallback(() => setReloadKey((k) => k + 1), []);
  useSaveProgress(token, items, setData, reload);

  // The selection is of this page's videos: another filter or page starts without one.
  function changePage(p: number) {
    setPage(p);
    setSelected(new Set());
  }
  function changeShow(v: Show) {
    setShow(v);
    changePage(1);
  }
  function changeSearch(v: string) {
    setSearch(v);
    changePage(1);
  }
  function resetFilters() {
    setSearch("");
    setShow("all");
    changePage(1);
  }
  function refresh() {
    setRefreshing(true);
    reload();
  }

  function toggle(savedId: number, on: boolean) {
    setSelected((s) => {
      const next = new Set(s);
      if (on) next.add(savedId);
      else next.delete(savedId);
      return next;
    });
  }
  const pageIds = items.flatMap((v) => (v.saved ? [v.saved.id] : []));
  const allSelected = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const someSelected = !allSelected && pageIds.some((id) => selected.has(id));
  function toggleAll() {
    setSelected(allSelected ? new Set() : new Set(pageIds));
  }

  async function confirmDelete() {
    if (!token || !deleting) return;
    const ids = deleting.videos.flatMap((v) => (v.saved ? [v.saved.id] : []));
    setDeleteBusy(true);
    try {
      const res = await api.deleteSavedVideos(token, ids);
      const n = res.deleted.length;
      const one = deleting.videos.length === 1 ? deleting.videos[0] : null;
      notify.success({
        title: n === 1 ? "Saved video deleted" : `${n} saved videos deleted`,
        message: [
          one ? `“${one.title}” is deleted.` : `${plural(n, "video was", "videos were")} deleted.`,
          res.freed_bytes > 0 ? `${formatFileSize(res.freed_bytes)} freed.` : null,
          "Save on the Video Agent page downloads a video again.",
        ]
          .filter(Boolean)
          .join(" "),
      });
      setSelected((s) => new Set([...s].filter((id) => !ids.includes(id))));
      setDeleting(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Could not delete",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setDeleteBusy(false);
    }
  }

  // Save again (asked to confirm) and Try again (a failed save) answer at once: the download runs in the background
  // and the card shows the progress.
  function confirmSaveAgain() {
    if (savingAgain) void saveAgain(savingAgain);
    setSavingAgain(null);
  }
  async function saveAgain(video: api.VideoItem) {
    const saved = video.saved;
    if (!token || !saved || startingIds.has(saved.id)) return;
    setStartingIds((ids) => new Set(ids).add(saved.id));
    try {
      const item = await api.saveVideoAgain(token, saved.id);
      setData((d) => {
        const next = withVideos(d, [item]);
        return next && item.saved ? { ...next, summary: moved(next.summary, stateOf(saved), stateOf(item.saved)) } : next;
      });
      if (item.saved?.status === "saving") {
        notify.info({
          title: saved.status === "failed" ? "Saving in the background" : "Saving again in the background",
          message:
            saved.status === "failed"
              ? `“${video.title}” is downloading in its highest resolution. You'll get a notification when it's ready.`
              : `“${video.title}” is downloading in its highest resolution. The saved copy is replaced when it's done.`,
        });
      }
    } catch (err) {
      notify.error({
        title: "Could not save the video again",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setStartingIds((ids) => {
        const next = new Set(ids);
        next.delete(saved.id);
        return next;
      });
    }
  }

  const showSkeleton = loading && data === null;
  const hasFilters = show !== "all" || search !== "";
  const selectedVideos = items.filter((v) => v.saved && selected.has(v.saved.id)); // listed ones only (not deleted)

  let library;
  if (showSkeleton) {
    library = (
      <div className="ui-saved-grid" aria-busy="true" aria-label="Saved videos (loading)">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="ui-saved-card" aria-hidden="true">
            <div className="ui-saved-media ui-sk" />
            <div className="ui-saved-body">
              <p className="ui-saved-title">
                <span className="ui-sk ui-sk-text">Fabric capacity billing in 60 seconds</span>
              </p>
              <span className="ui-saved-channel">
                <span className="ui-sk ui-sk-text">Microsoft Azure</span>
              </span>
              <span className="ui-sk ui-sk-text">Ready to post · 1080p · 8.1 MB</span>
            </div>
            <div className="ui-saved-foot">
              <span className="ui-sk ui-sk-text">Preview</span>
            </div>
          </div>
        ))}
      </div>
    );
  } else if (loadError && data === null) {
    library = (
      <Notice
        tone="error"
        action={
          <Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />} onClick={refresh}>
            Retry
          </Button>
        }
      >
        Couldn't load saved videos. {loadError}
      </Notice>
    );
  } else if (summary?.count === 0) {
    library = (
      <EmptyPanel
        icon={IconMovie}
        title="No saved videos yet."
        description="Save a video on the Video Agent page: it downloads in its highest resolution and shows here, ready to preview, have AI write its LinkedIn caption and send it for approval."
        action={
          <Button component={Link} to="/videos" variant="default" leftSection={<IconBrandYoutube size={18} stroke={1.75} aria-hidden="true" />}>
            Open the Video Agent
          </Button>
        }
      />
    );
  } else if (items.length === 0) {
    library = (
      <EmptyPanel
        icon={IconFilterOff}
        title={search ? "No saved videos match." : `No saved videos are “${SHOW_LABELS[show]}”.`}
        description={search ? "Try another word, or show every saved video again." : "Choose All to see every saved video."}
        action={
          <Button variant="default" onClick={resetFilters}>
            Show all saved videos
          </Button>
        }
      />
    );
  } else {
    library = (
      <div className="ui-saved-grid" data-loading={loading || undefined} data-selecting={selectedVideos.length > 0 || undefined}>
        {items.map((v) => (
          <SavedVideoCard
            key={v.id}
            video={v}
            selected={!!v.saved && selected.has(v.saved.id)}
            starting={!!v.saved && startingIds.has(v.saved.id)}
            onSelect={(on) => v.saved && toggle(v.saved.id, on)}
            onPreview={() => openPreview(v)}
            onPost={() => openPost(v)}
            onSchedule={() => openSchedule(v)}
            onUnschedule={() => openUnschedule(v)}
            onDownload={() => void download(v)}
            onSaveAgain={() => setSavingAgain(v)}
            onTryAgain={() => void saveAgain(v)}
            onDelete={() => setDeleting({ videos: [v] })}
          />
        ))}
      </div>
    );
  }

  const filterOptions = (Object.keys(SHOW_LABELS) as Show[])
    .filter((value) => ALWAYS_SHOWN.includes(value) || value === show || (summary?.[value as api.SavedVideoState] ?? 0) > 0)
    .map((value) => {
      const count = summary ? (value === "all" ? summary.count : summary[value]) : 0;
      return {
        value,
        ariaLabel: `${SHOW_LABELS[value]}, ${count}`,
        label: (
          <>
            <span className="ui-choice-count" aria-hidden="true">
              {count}
            </span>
            {SHOW_LABELS[value]}
          </>
        ),
      };
    });

  const caption = summary
    ? summary.count === 0
      ? "Videos saved from the Video Agent show here."
      : `${plural(summary.count, "video", "videos")} · ${formatFileSize(summary.total_bytes)} in the app's file storage · newest save first`
    : "Loading…";

  return (
    <>
      <PageHeader
        icon={IconMovie}
        eyebrow="Library"
        title="Saved videos"
        description="Every video saved from the Video Agent, in its highest resolution. In its Preview, AI writes the LinkedIn caption; send it for approval (Marketing, then the Director), and post it on LinkedIn once it is approved."
        refresh={{ label: "Refresh saved videos", onClick: refresh, loading: refreshing }}
      />
      <PageBody>
        <SectionCard
          title="Saved videos"
          count={showSkeleton || !summary ? undefined : summary.count}
          caption={caption}
          busy={loading}
          actions={<SearchField value={search} onChange={changeSearch} placeholder="Search title or channel" shortcut="/" />}
        >
          {summary && summary.count > 0 && (
            <div className="ui-saved-toolbar">
              <ChoiceBar variant="pills" showCheck={false} label="Show saved videos" value={show} onChange={changeShow} options={filterOptions} />
              {items.length > 0 && (
                <Checkbox
                  label="Select all on this page"
                  checked={allSelected}
                  indeterminate={someSelected}
                  onChange={toggleAll}
                  className="ui-saved-select-all"
                />
              )}
            </div>
          )}
          {library}
          {!showSkeleton && total > PAGE_SIZE && (
            <PaginationBar page={page} pageSize={PAGE_SIZE} total={total} noun="saved video" onChange={changePage} />
          )}
          {hasFilters && items.length > 0 && total <= PAGE_SIZE && summary && (
            <p className="ui-assets-filter-note">
              Showing {total} of {plural(summary.count, "saved video", "saved videos")}
            </p>
          )}
        </SectionCard>
        <SelectionBar count={selectedVideos.length} noun="video" onClear={() => setSelected(new Set())}>
          <Button
            variant="danger"
            leftSection={<IconTrash size={18} stroke={1.75} aria-hidden="true" />}
            onClick={() => setDeleting({ videos: selectedVideos })}
          >
            Delete
          </Button>
        </SelectionBar>
      </PageBody>

      <ConfirmDialog
        opened={deleting !== null}
        title={deleting && deleting.videos.length > 1 ? `Delete ${deleting.videos.length} saved videos` : "Delete saved video"}
        confirmLabel={deleting && deleting.videos.length > 1 ? `Delete ${deleting.videos.length} videos` : "Delete video"}
        danger
        loading={deleteBusy}
        onClose={() => !deleteBusy && setDeleting(null)}
        onConfirm={confirmDelete}
      >
        {deleting && <DeleteSentence videos={deleting.videos} />}
      </ConfirmDialog>

      <ConfirmDialog
        opened={savingAgain !== null}
        title="Save again"
        confirmLabel="Save again"
        onClose={() => setSavingAgain(null)}
        onConfirm={confirmSaveAgain}
      >
        {savingAgain?.saved && (
          <>
            Download “{savingAgain.title}” again in the highest resolution YouTube has? It saves in the background and
            replaces the saved copy{savedDetails(savingAgain.saved) ? ` (${savedDetails(savingAgain.saved)})` : ""} when
            it's done.{savingAgain.saved.posted_at ? " It stays marked as posted on LinkedIn." : ""}
          </>
        )}
      </ConfirmDialog>

      {dialogs}
    </>
  );
}

// What Delete removes: the MP4s (and their size), the record of a LinkedIn post, a save still running; what stays.
function DeleteSentence({ videos }: { videos: api.VideoItem[] }) {
  const saved = videos.flatMap((v) => (v.saved ? [v.saved] : []));
  const files = saved.filter((s) => s.status === "ready");
  const bytes = files.reduce((sum, s) => sum + (s.file_size ?? 0), 0);
  const posted = saved.filter((s) => s.posted_at).length;
  const running = saved.filter((s) => s.status === "saving").length;
  const one = videos.length === 1;
  const parts = [one ? `Delete “${videos[0].title}”?` : `Delete these ${videos.length} saved videos?`];
  if (files.length > 0) {
    const what = one ? "Its MP4" : files.length === videos.length ? "Their MP4s" : plural(files.length, "MP4", "MP4s");
    const record = posted > 0 ? `, with the record that ${one ? "it was" : `${posted} of them were`} posted on LinkedIn` : "";
    parts.push(
      `${what}${bytes > 0 ? ` (${formatFileSize(bytes)})` : ""} ${files.length === 1 ? "is" : "are"} removed from the app's file storage${record}.`,
    );
  }
  if (running > 0) {
    parts.push(one ? "Its save stops and what it downloaded so far is removed." : `${plural(running, "save", "saves")} still running stop.`);
  } else if (one && saved[0]?.status === "failed") {
    parts.push("Its save failed, so there is no MP4 to remove.");
  }
  parts.push(
    `${one ? "The video stays" : "The videos stay"} in the Video Agent's list, where Save downloads ${one ? "it" : "them"} again. This can't be undone.`,
  );
  return <>{parts.join(" ")}</>;
}

// One saved video: its poster (a still from the video; click to preview) with length and quality, title, channel,
// state, and what it offers. Saving: its progress. Couldn't save: why, and Try again.
function SavedVideoCard({
  video,
  selected,
  starting,
  onSelect,
  onPreview,
  onPost,
  onSchedule,
  onUnschedule,
  onDownload,
  onSaveAgain,
  onTryAgain,
  onDelete,
}: {
  video: api.VideoItem;
  selected: boolean;
  /** Its Save again request is on its way. */
  starting: boolean;
  onSelect: (on: boolean) => void;
  onPreview: () => void;
  onPost: () => void;
  /** Schedule, or change the time (approved, not posted). */
  onSchedule: () => void;
  onUnschedule: () => void;
  onDownload: () => void;
  /** Asks to confirm first: it replaces the saved copy. */
  onSaveAgain: () => void;
  /** A failed save: starts at once. */
  onTryAgain: () => void;
  onDelete: () => void;
}) {
  const saved = video.saved;
  if (!saved) return null;
  const ready = saved.status === "ready";
  const quality = qualityLabel(saved.resolution);
  const low = isLowQuality(saved);

  let state;
  if (starting) {
    state = <SavingProgress title={video.title} progress={STARTING} starting block />;
  } else if (saved.status === "saving") {
    state = <SavingProgress title={video.title} progress={saved.progress ?? WAITING} block />;
  } else if (saved.status === "failed") {
    state = (
      <div className="ui-saved-state">
        <StatusChip tone="danger" label="Couldn't save" />
        {saved.error && (
          <span className="ui-saved-error" title={saved.error}>
            {saved.error}
          </span>
        )}
      </div>
    );
  } else {
    state = (
      <div className="ui-saved-state">
        <StatusChip kind="video" value={videoStatusValue(saved)} />
        {isDueVideo(saved) && <StatusChip tone="danger" label="Due now" withIcon={false} />}
        <span className="ui-saved-meta">
          {saved.posted_at
            ? `Posted ${formatDate(saved.posted_at)}${saved.posted_by ? ` by ${saved.posted_by}` : ""}`
            : saved.review_stage === "scheduled" && saved.scheduled_for
              ? `Scheduled for ${formatDateTime(saved.scheduled_for)}`
              : `Saved ${saved.saved_at ? formatDate(saved.saved_at) : ""}${saved.saved_by ? ` by ${saved.saved_by}` : ""}`}
        </span>
      </div>
    );
  }

  return (
    <article className="ui-saved-card" data-selected={selected || undefined} aria-label={video.title}>
      <div className="ui-saved-media">
        {ready ? (
          <button type="button" className="ui-saved-poster" onClick={onPreview} aria-label={`Preview “${video.title}”`}>
            <VideoPoster url={saved.poster_url} />
            <span className="ui-saved-play" aria-hidden="true">
              <IconPlayerPlayFilled size={22} />
            </span>
          </button>
        ) : (
          <span className="ui-saved-poster ui-saved-poster-empty" aria-hidden="true">
            {saved.status === "failed" && !starting ? (
              <IconAlertTriangle size={26} stroke={1.5} />
            ) : (
              <IconDownload size={26} stroke={1.5} />
            )}
          </span>
        )}
        {ready && quality && (
          <span className="ui-saved-badge ui-saved-badge-quality" data-low={low || undefined}>
            {quality}
          </span>
        )}
        <span className="ui-saved-badge ui-saved-badge-length">{formatDuration(video.duration_seconds)}</span>
        <Checkbox
          className="ui-saved-select"
          checked={selected}
          onChange={(e) => onSelect(e.currentTarget.checked)}
          aria-label={`Select “${video.title}”`}
        />
      </div>

      <div className="ui-saved-body">
        <p className="ui-saved-title" title={video.title}>
          {video.title}
        </p>
        <span className="ui-saved-channel">
          {[video.channel, ready && saved.file_size !== null ? formatFileSize(saved.file_size) : null].filter(Boolean).join(" · ")}
        </span>
        {state}
        {low && !starting && (
          <p className="ui-saved-hint">
            <IconAlertTriangle size={14} stroke={1.75} aria-hidden="true" />
            <span>
              Saved in {quality} only.{" "}
              <button type="button" className="ui-saved-hint-action" onClick={onSaveAgain}>
                Save again
              </button>{" "}
              for the highest resolution.
            </span>
          </p>
        )}
      </div>

      <div className="ui-saved-foot">
        <div className="ui-saved-actions">
          {ready && (
            <Button
              variant="default"
              size="sm"
              leftSection={<IconPlayerPlayFilled size={14} aria-hidden="true" />}
              onClick={onPreview}
              aria-label={`Preview “${video.title}”`}
            >
              Preview
            </Button>
          )}
          {ready &&
            (saved.review_stage === "posted" ? (
              saved.post_url && (
                <Button
                  component="a"
                  href={saved.post_url}
                  target="_blank"
                  rel="noreferrer"
                  variant="default"
                  size="sm"
                  leftSection={<IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />}
                  aria-label={`View the LinkedIn post of “${video.title}” (opens in a new tab)`}
                >
                  View post
                </Button>
              )
            ) : (
              isPostableVideo(saved) && (
                <Button
                  variant="default"
                  size="sm"
                  leftSection={<IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />}
                  onClick={onPost}
                  aria-label={`Post “${video.title}” on LinkedIn`}
                >
                  Post
                </Button>
              )
            ))}
          {saved.status === "failed" && !starting && (
            <Button
              variant="default"
              size="sm"
              leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
              onClick={onTryAgain}
              aria-label={`Try again to save “${video.title}”`}
            >
              Try again
            </Button>
          )}
        </div>
        <Menu position="bottom-end" width={270}>
          <Menu.Target>
            <IconButton label={`More actions for “${video.title}”`} noTooltip>
              <IconDots size={18} stroke={1.75} aria-hidden="true" />
            </IconButton>
          </Menu.Target>
          <Menu.Dropdown>
            {ready && (
              <Menu.Item leftSection={<IconDownload size={16} stroke={1.75} aria-hidden="true" />} onClick={onDownload}>
                Download MP4
              </Menu.Item>
            )}
            {ready && isPostableVideo(saved) && (
              <Menu.Item leftSection={<IconCalendarEvent size={16} stroke={1.75} aria-hidden="true" />} onClick={onSchedule}>
                {saved.review_stage === "scheduled" ? "Change time" : "Schedule"}
                <span className="ui-menu-hint">A reminder at the IST time you pick</span>
              </Menu.Item>
            )}
            {ready && saved.review_stage === "scheduled" && (
              <Menu.Item leftSection={<IconCalendarOff size={16} stroke={1.75} aria-hidden="true" />} onClick={onUnschedule}>
                Cancel schedule
              </Menu.Item>
            )}
            {ready && (
              <Menu.Item
                leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
                onClick={onSaveAgain}
                disabled={starting}
              >
                Save again
                <span className="ui-menu-hint">Highest resolution, replaces this copy</span>
              </Menu.Item>
            )}
            <Menu.Item
              component="a"
              href={video.url}
              target="_blank"
              rel="noreferrer"
              leftSection={<IconBrandYoutube size={16} stroke={1.75} aria-hidden="true" />}
            >
              Open on YouTube
            </Menu.Item>
            <Menu.Divider />
            <Menu.Item data-danger leftSection={<IconTrash size={16} stroke={1.75} aria-hidden="true" />} onClick={onDelete}>
              {saved.status === "saving" ? "Stop and delete" : "Delete"}
            </Menu.Item>
          </Menu.Dropdown>
        </Menu>
      </div>
    </article>
  );
}
