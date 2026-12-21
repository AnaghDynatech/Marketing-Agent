import { Fragment, useCallback, useEffect, useState } from "react";
import { Button, Pagination, Select, Table } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  IconBrandLinkedin,
  IconBrandYoutube,
  IconDownload,
  IconFilterOff,
  IconPlayerPlay,
  IconRefresh,
  IconSelector,
  IconVideoPlus,
  IconX,
} from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { useAuth } from "../auth/AuthContext";
import { formatDate, formatDateTime, formatDuration } from "../lib/format";
import { notify, type NotifyTone } from "../lib/notify";
import { videoStatusValue } from "../lib/status";
import { STARTING, WAITING, isPostableVideo, plural, savedDetails, withVideos } from "../lib/savedVideos";
import { useSaveProgress } from "../lib/useSaveProgress";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { TableCard } from "../components/ui/TableCard";
import { SearchField } from "../components/ui/SearchField";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice, type NoticeTone } from "../components/ui/Notice";
import { LeftOutLine, ListNotice } from "../components/ui/ListNotice";
import { ClampedText } from "../components/ui/ClampedText";
import { StatusChip } from "../components/ui/StatusChip";
import { ExternalLink } from "../components/ui/ExternalLink";
import { SavingProgress } from "../components/SavingProgress";
import { useSavedVideoDialogs } from "../components/useSavedVideoDialogs";

const INDUSTRIES = ["IT"];
const PAGE_SIZE = 12;

type Show = "all" | "saved" | "posted";
const SHOW_OPTIONS: { value: Show; label: string }[] = [
  { value: "all", label: "All videos" },
  { value: "saved", label: "Saved" },
  { value: "posted", label: "Posted on LinkedIn" },
];
const SHOW_SUMMARY: Record<Show, string | null> = { all: null, saved: "saved only", posted: "posted only" };

const COUNT_OPTIONS = Array.from({ length: api.MAX_VIDEOS_PER_RUN }, (_, i) => ({
  value: String(i + 1),
  label: i === 0 ? "1 video" : `${i + 1} videos`,
}));

const RUN_TITLES: Record<api.VideoRunResult["status"], string> = {
  ok: "Videos kept",
  no_new: "No new videos",
  no_match: "No video kept",
  failed: "The Video Agent couldn't run",
  in_progress: "Already running",
};

function runToastTone(run: api.VideoRunResult): NotifyTone {
  if (run.status === "failed") return "danger";
  if (run.status === "ok") return run.warnings.length || run.skipped_sources.length ? "warning" : "success";
  return "info";
}

function runNoticeTone(run: api.VideoRunResult): NoticeTone {
  if (run.status === "failed") return "error";
  if (run.status === "ok") return "success";
  return "info";
}

// What the run looked at, under its message.
function runSentence(run: api.VideoRunResult): string {
  if (run.status === "failed" || run.status === "in_progress") return "Nothing was kept.";
  if (run.status === "no_new") return "Run it again once the channels have posted something new.";
  if (run.checked_count < run.new_count) {
    return `Looked at ${run.checked_count} of ${plural(run.new_count, "new video", "new videos")}; the rest wait for the next run.`;
  }
  return `Looked at ${plural(run.checked_count, "new video", "new videos")}.`;
}

function VideosHead() {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th className="ui-videos-col-title">Title</Table.Th>
        <Table.Th>Description</Table.Th>
        <Table.Th className="ui-videos-col-duration">Duration</Table.Th>
        <Table.Th className="ui-videos-col-channel">Channel</Table.Th>
        <Table.Th className="ui-videos-col-save">Save &amp; post</Table.Th>
      </Table.Tr>
    </Table.Thead>
  );
}

// Save starts a background download in the highest resolution -> Saving with its progress -> Preview (plays it here,
// with its LinkedIn caption to write and send for approval) and its review stage -> Post (once the Director approved
// the caption) -> Posted. A failed save says why and offers Try again.
function SaveCell({
  video,
  starting,
  onSave,
  onPreview,
  onPost,
}: {
  video: api.VideoItem;
  /** The Save request itself is on its way. */
  starting: boolean;
  onSave: () => void;
  onPreview: () => void;
  onPost: () => void;
}) {
  const saved = video.saved;
  if (starting && (!saved || saved.status === "failed")) {
    return <SavingProgress title={video.title} progress={STARTING} starting />;
  }
  if (!saved || saved.status === "failed") {
    return (
      <div className="ui-videos-save">
        {saved && (
          <>
            <StatusChip tone="danger" label="Couldn't save" />
            {saved.error && (
              <span className="ui-videos-save-error" title={saved.error}>
                {saved.error}
              </span>
            )}
          </>
        )}
        <Button
          variant="default"
          size="sm"
          leftSection={
            saved ? (
              <IconRefresh size={16} stroke={1.75} aria-hidden="true" />
            ) : (
              <IconDownload size={16} stroke={1.75} aria-hidden="true" />
            )
          }
          onClick={onSave}
          aria-label={`${saved ? "Try again to save" : "Save"} “${video.title}”`}
        >
          {saved ? "Try again" : "Save"}
        </Button>
      </div>
    );
  }
  if (saved.status === "saving") {
    return <SavingProgress title={video.title} progress={saved.progress ?? WAITING} />;
  }
  const preview = (
    <Button
      variant="default"
      size="sm"
      leftSection={<IconPlayerPlay size={16} stroke={1.75} aria-hidden="true" />}
      onClick={onPreview}
      aria-label={`Preview “${video.title}”`}
    >
      Preview
    </Button>
  );
  if (saved.review_stage === "posted") {
    return (
      <div className="ui-videos-save">
        <div className="ui-videos-save-actions">
          {preview}
          <StatusChip kind="video" value="posted" />
        </div>
        {saved.post_url && (
          <ExternalLink href={saved.post_url} size="sm">
            View post
          </ExternalLink>
        )}
        <span className="ui-videos-save-meta">
          {formatDate(saved.posted_at)}
          {saved.posted_by ? ` by ${saved.posted_by}` : ""}
        </span>
      </div>
    );
  }
  return (
    <div className="ui-videos-save">
      <div className="ui-videos-save-actions">
        {preview}
        {isPostableVideo(saved) ? (
          <Button
            variant="default"
            size="sm"
            leftSection={<IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />}
            onClick={onPost}
            aria-label={`Post “${video.title}” on LinkedIn`}
          >
            Post
          </Button>
        ) : (
          <StatusChip kind="video" value={videoStatusValue(saved)} />
        )}
      </div>
      <span className="ui-videos-save-meta">
        {saved.review_stage === "scheduled" && saved.scheduled_for
          ? `Scheduled for ${formatDateTime(saved.scheduled_for)}`
          : `Saved · ${savedDetails(saved)}`}
      </span>
    </div>
  );
}

export default function Videos() {
  const { token } = useAuth();
  const [industry, setIndustry] = useState<string>(INDUSTRIES[0]);
  const [search, setSearch] = useState("");
  const [debouncedSearch] = useDebouncedValue(search, 350);
  const [show, setShow] = useState<Show>("all");
  const [page, setPage] = useState(1);

  const [data, setData] = useState<api.VideoListResponse | null>(null);
  // Which query the current `data` / `loadError` answer; `loading` is derived from it.
  const [answered, setAnswered] = useState<{ key: string; error: string | null } | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [refreshing, setRefreshing] = useState(false); // the header's Refresh button was used and its load is running

  const [count, setCount] = useState(String(api.DEFAULT_VIDEOS_PER_RUN));
  const [running, setRunning] = useState(false);
  const [lastRun, setLastRun] = useState<api.VideoRunResult | null>(null);

  const [startingIds, setStartingIds] = useState<ReadonlySet<number>>(new Set()); // Save requests on their way
  const showFresh = useCallback((fresh: api.VideoItem[]) => setData((d) => withVideos(d, fresh)), []);
  const { openPreview, openPost, dialogs } = useSavedVideoDialogs(token, showFresh);

  const queryKey = [industry, debouncedSearch, show, page, reloadKey].join("|");
  const loading = answered?.key !== queryKey;
  const loadError = answered?.error ?? null;

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    api
      .listVideos(token, {
        industry,
        search: debouncedSearch || undefined,
        state: show === "all" ? undefined : show,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      })
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setAnswered({ key: queryKey, error: null });
        setRefreshing(false);
      })
      .catch((err) => {
        if (cancelled) return;
        const message = err instanceof ApiError ? err.message : "Failed to load videos.";
        setAnswered({ key: queryKey, error: message });
        setRefreshing(false);
        notify.error({ title: "Could not load videos", message });
      });
    return () => {
      cancelled = true;
    };
  }, [token, industry, debouncedSearch, show, page, reloadKey, queryKey]);

  const total = data?.total ?? 0;
  const items = data?.items ?? [];
  useSaveProgress(token, items, setData);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const rangeFrom = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const rangeTo = Math.min(total, (page - 1) * PAGE_SIZE + items.length);
  const hasActiveFilters = search !== "" || show !== "all";

  // Every filter change starts again from the first page.
  function changeIndustry(v: string) {
    setIndustry(v);
    setPage(1);
  }
  function changeSearch(v: string) {
    setSearch(v);
    setPage(1);
  }
  function changeShow(v: Show) {
    setShow(v);
    setPage(1);
  }
  function resetFilters() {
    setSearch("");
    setShow("all");
    setPage(1);
  }
  function reload() {
    setRefreshing(true);
    setReloadKey((k) => k + 1);
  }

  async function runAgent() {
    if (!token || running) return;
    const n = Number(count);
    setRunning(true);
    setLastRun(null);
    const id = `video-run-${Date.now()}`;
    notify.loading({
      id,
      title: "Video Agent is running...",
      message: `Checking the newest videos from your YouTube sources to keep up to ${plural(n, "video", "videos")}. This can take a few minutes. Feel free to keep working.`,
    });
    try {
      const run = await api.runVideoAgent(token, industry, n);
      setLastRun(run);
      notify.update({ id, tone: runToastTone(run), title: RUN_TITLES[run.status], message: run.message, autoClose: 6000 });
      if (run.status === "ok") {
        setPage(1);
        reload();
      }
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "The Video Agent couldn't run. Try again.";
      notify.update({ id, tone: "danger", title: "The Video Agent couldn't run", message, autoClose: 8000 });
    } finally {
      setRunning(false);
    }
  }

  // Save answers at once: the download runs in the background and its row shows the progress.
  async function saveVideo(video: api.VideoItem) {
    if (!token || startingIds.has(video.id)) return;
    setStartingIds((ids) => new Set(ids).add(video.id));
    try {
      const item = await api.saveVideo(token, video.id);
      setData((d) => withVideos(d, [item]));
      if (item.saved?.status === "saving") {
        notify.info({
          title: "Saving in the background",
          message: `“${video.title}” is downloading in its highest resolution. Keep working: you'll get a notification when it's ready.`,
        });
      }
    } catch (err) {
      notify.error({
        title: "Could not save the video",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setStartingIds((ids) => {
        const next = new Set(ids);
        next.delete(video.id);
        return next;
      });
    }
  }

  const showSkeleton = loading && data === null;

  let body;
  if (showSkeleton) {
    body = (
      <Table className="ui-videos-table" aria-busy="true" aria-label="Videos (loading)">
        <VideosHead />
        <Table.Tbody>
          {Array.from({ length: 6 }).map((_, i) => (
            <Table.Tr key={i} aria-hidden="true">
              <Table.Td>
                <span className="ui-sk ui-sk-text">Fabric capacity billing in 60 seconds</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">How capacity is billed and which settings change the cost.</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">1:35</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Microsoft Azure</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Save</span>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  } else if (loadError && data === null) {
    body = (
      <div className="ui-table-card-pad">
        <Notice
          tone="error"
          action={
            <Button
              variant="default"
              leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
              onClick={reload}
            >
              Retry
            </Button>
          }
        >
          Couldn't load videos. {loadError}
        </Notice>
      </div>
    );
  } else if (items.length === 0) {
    body = hasActiveFilters ? (
      search === "" ? (
        <EmptyPanel
          icon={IconFilterOff}
          title={show === "saved" ? "No video is saved yet." : "No saved video is posted yet."}
          description={
            show === "saved"
              ? "Save downloads a video from YouTube into the app, so you can preview it here and post it on LinkedIn."
              : "A saved video shows here once someone posts it on LinkedIn and confirms it with Post."
          }
          action={
            <Button variant="default" onClick={resetFilters}>
              Show all videos
            </Button>
          }
        />
      ) : (
        <EmptyPanel
          icon={IconFilterOff}
          title="No videos match these filters."
          description="Try another word, or clear the filters to see every kept video again."
          action={
            <Button variant="default" onClick={resetFilters}>
              Clear filters
            </Button>
          }
        />
      )
    ) : (
      <EmptyPanel
        icon={IconBrandYoutube}
        title="No videos kept yet."
        description="Find new videos checks the videos your YouTube sources uploaded in the last 20 days (Shorts are never included) and keeps the ones that are 3 minutes or shorter, inside Dynatech's scope and made by Microsoft about its own products and updates (never customer stories)."
        action={
          <Button variant="default" onClick={runAgent} loading={running}>
            Find new videos
          </Button>
        }
      />
    );
  } else {
    body = (
      <Table className="ui-videos-table" highlightOnHover aria-label="Kept videos" data-loading={loading || undefined}>
        <VideosHead />
        <Table.Tbody>
          {items.map((v) => (
            <Table.Tr key={v.id}>
              <Table.Td className="ui-videos-col-title">
                <a className="ui-videos-title" href={v.url} target="_blank" rel="noreferrer" title={v.title}>
                  {v.title}
                  <span className="sr-only"> (opens YouTube in a new tab)</span>
                </a>
              </Table.Td>
              <Table.Td>
                <ClampedText text={v.description} empty="No description on YouTube" />
              </Table.Td>
              <Table.Td className="ui-cell-muted ui-videos-col-duration">{formatDuration(v.duration_seconds)}</Table.Td>
              <Table.Td className="ui-videos-col-channel">{v.channel}</Table.Td>
              <Table.Td className="ui-videos-col-save">
                <SaveCell
                  video={v}
                  starting={startingIds.has(v.id)}
                  onSave={() => saveVideo(v)}
                  onPreview={() => openPreview(v)}
                  onPost={() => openPost(v)}
                />
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  }

  const summaryParts = [
    industry,
    SHOW_SUMMARY[show],
    debouncedSearch ? `matching “${debouncedSearch}”` : null,
    "newest upload first",
  ].filter(Boolean) as string[];

  const runProblems = lastRun
    ? [
        ...lastRun.warnings.map((w) => ({ key: `w-${w}`, content: w })),
        ...lastRun.skipped_sources.map((s) => ({
          key: `s-${s.url}`,
          content: `${s.category} couldn't be read: ${s.reason}`,
        })),
      ]
    : [];

  return (
    <>
      <PageHeader
        icon={IconBrandYoutube}
        eyebrow="Create"
        title="Video Agent"
        description="Keeps regular YouTube videos (never Shorts) that your YouTube sources uploaded in the last 20 days and that are 3 minutes or shorter, inside Dynatech's scope and made by Microsoft about its own products, services and updates. A scope judge reads each video's title and YouTube description, and leaves out the rest, including customer stories, case studies and people's stories. Save downloads a video in its highest resolution in the background; then you can preview it, have AI write its LinkedIn caption and send it for approval. It can be posted once the Director approves it."
        refresh={{ label: "Refresh videos", onClick: reload, loading: refreshing }}
        actions={
          <div className="ui-video-run-controls">
            <Select
              aria-label="How many videos to keep"
              data={COUNT_OPTIONS}
              value={count}
              onChange={(v) => v && setCount(v)}
              w={130}
              allowDeselect={false}
              disabled={running}
              rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
            />
            <Button
              leftSection={<IconVideoPlus size={18} stroke={1.75} aria-hidden="true" />}
              onClick={runAgent}
              loading={running}
            >
              Find new videos
            </Button>
          </div>
        }
      />
      <PageBody>
        {lastRun && (
          <div className="ui-video-run-result">
            <Notice
              tone={runNoticeTone(lastRun)}
              title={lastRun.message}
              action={
                <Button
                  variant="subtle"
                  leftSection={<IconX size={16} stroke={1.75} aria-hidden="true" />}
                  onClick={() => setLastRun(null)}
                >
                  Dismiss
                </Button>
              }
            >
              {runSentence(lastRun)}
              {lastRun.log_file && (
                <span className="ui-video-run-log">
                  {" "}
                  The full process log is saved in <code>{lastRun.log_file}</code>.
                </span>
              )}
            </Notice>
            <ListNotice
              tone="info"
              label={`${plural(lastRun.left_out.length, "video", "videos")} left out`}
              items={lastRun.left_out.map((x) => ({
                key: x.url,
                content: <LeftOutLine title={x.title} url={x.url} reason={x.reason} />,
              }))}
            />
            <ListNotice
              tone="warning"
              label={plural(runProblems.length, "problem", "problems")}
              items={runProblems}
            />
          </div>
        )}

        <TableCard
          title="Kept videos"
          count={showSkeleton ? undefined : total}
          busy={loading}
          summary={
            <span className="ui-summary-line">
              {summaryParts.map((part, i) => (
                <Fragment key={part}>
                  {i > 0 && <span className="ui-summary-dot" aria-hidden="true" />}
                  <span>{part}</span>
                </Fragment>
              ))}
              {hasActiveFilters && (
                <>
                  <span className="ui-summary-dot" aria-hidden="true" />
                  <button type="button" className="ui-clear-filters" onClick={resetFilters}>
                    <IconFilterOff size={16} stroke={1.75} aria-hidden="true" />
                    Clear filters
                  </button>
                </>
              )}
            </span>
          }
          actions={
            <SearchField
              value={search}
              onChange={changeSearch}
              placeholder="Search title, description or channel"
              shortcut="/"
            />
          }
          band={
            <div className="ui-topics-filters">
              <Select
                label="Industry"
                data={INDUSTRIES}
                value={industry}
                onChange={(v) => v && changeIndustry(v)}
                w={140}
                allowDeselect={false}
                rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
              />
              <Select
                label="Show"
                data={SHOW_OPTIONS}
                value={show}
                onChange={(v) => v && changeShow(v as Show)}
                w={190}
                allowDeselect={false}
                rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
              />
            </div>
          }
          footer={
            total > 0 ? (
              <>
                <span className="ui-topics-footer-range" aria-live="polite">
                  Showing {rangeFrom}–{rangeTo} of {plural(total, "video", "videos")}
                </span>
                {totalPages > 1 && (
                  <Pagination total={totalPages} value={page} onChange={setPage} aria-label="Videos pages" />
                )}
              </>
            ) : undefined
          }
        >
          {body}
        </TableCard>
      </PageBody>

      {dialogs}
    </>
  );
}
