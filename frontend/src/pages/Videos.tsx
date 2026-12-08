import { Fragment, useEffect, useState } from "react";
import { Button, Pagination, SegmentedControl, Select } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  IconBrandYoutube,
  IconFilterOff,
  IconRefresh,
  IconSelector,
  IconVideoPlus,
  IconX,
} from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { useAuth } from "../auth/AuthContext";
import { notify, type NotifyTone } from "../lib/notify";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { TableCard } from "../components/ui/TableCard";
import { SearchField } from "../components/ui/SearchField";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { VideoCard, VideoCardSkeleton } from "../components/ui/VideoCard";

const INDUSTRIES = ["IT"];
const PAGE_SIZE = 12;
const SKELETON_CARDS = 6;

const COUNT_OPTIONS = Array.from({ length: api.MAX_VIDEOS_PER_RUN }, (_, i) => ({
  value: String(i + 1),
  label: i === 0 ? "1 video" : `${i + 1} videos`,
}));

const KIND_PHRASE: Record<api.VideoKind, string> = {
  all: "videos and Shorts",
  video: "videos only",
  short: "Shorts only",
};

const RUN_TITLES: Record<api.VideoRunResult["status"], string> = {
  ok: "Videos saved",
  no_new: "No new videos",
  failed: "Couldn't find new videos",
  in_progress: "Already running",
};

function runTone(run: api.VideoRunResult): NotifyTone {
  if (run.status === "failed") return "danger";
  if (run.status === "ok") return run.warnings.length || run.skipped_sources.length ? "warning" : "success";
  return "info";
}

export default function Videos() {
  const { token } = useAuth();
  const [industry, setIndustry] = useState<string>(INDUSTRIES[0]);
  const [kind, setKind] = useState<api.VideoKind>("all");
  const [search, setSearch] = useState("");
  const [debouncedSearch] = useDebouncedValue(search, 350);
  const [page, setPage] = useState(1);

  const [data, setData] = useState<api.VideoListResponse | null>(null);
  // Which query the current `data` / `loadError` answer; `loading` is derived from it.
  const [answered, setAnswered] = useState<{ key: string; error: string | null } | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [count, setCount] = useState(String(api.DEFAULT_VIDEOS_PER_RUN));
  const [running, setRunning] = useState(false);
  const [lastRun, setLastRun] = useState<api.VideoRunResult | null>(null);

  const queryKey = [industry, kind, debouncedSearch, page, reloadKey].join("|");
  const loading = answered?.key !== queryKey;
  const loadError = answered?.error ?? null;

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    api
      .listVideos(token, {
        industry,
        kind,
        search: debouncedSearch || undefined,
        limit: PAGE_SIZE,
        offset: (page - 1) * PAGE_SIZE,
      })
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setAnswered({ key: queryKey, error: null });
      })
      .catch((err) => {
        if (cancelled) return;
        const message = err instanceof ApiError ? err.message : "Failed to load videos.";
        setAnswered({ key: queryKey, error: message });
        notify.error({ title: "Could not load videos", message });
      });
    return () => {
      cancelled = true;
    };
  }, [token, industry, kind, debouncedSearch, page, reloadKey, queryKey]);

  const total = data?.total ?? 0;
  const items = data?.items ?? [];
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const rangeFrom = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const rangeTo = Math.min(total, (page - 1) * PAGE_SIZE + items.length);
  const hasActiveFilters = kind !== "all" || search !== "";

  // Every filter change starts again from the first page.
  function changeIndustry(v: string) {
    setIndustry(v);
    setPage(1);
  }
  function changeKind(v: api.VideoKind) {
    setKind(v);
    setPage(1);
  }
  function changeSearch(v: string) {
    setSearch(v);
    setPage(1);
  }
  function resetFilters() {
    setKind("all");
    setSearch("");
    setPage(1);
  }
  function reload() {
    setReloadKey((k) => k + 1);
  }

  async function findNewVideos() {
    if (!token || running) return;
    const n = Number(count);
    setRunning(true);
    const id = `video-run-${Date.now()}`;
    notify.loading({
      id,
      title: "Finding new videos...",
      message: `Reading your YouTube sources and summarising up to ${n} new ${n === 1 ? "video" : "videos"}. This can take a minute or two. Feel free to keep working.`,
    });
    try {
      const run = await api.findVideos(token, industry, n);
      setLastRun(run);
      notify.update({ id, tone: runTone(run), title: RUN_TITLES[run.status], message: run.message, autoClose: 6000 });
      if (run.status === "ok") {
        setPage(1);
        reload();
      }
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Couldn't find new videos. Try again.";
      notify.update({ id, tone: "danger", title: "Couldn't find new videos", message, autoClose: 8000 });
    } finally {
      setRunning(false);
    }
  }

  const showSkeleton = loading && data === null;

  let body;
  if (showSkeleton) {
    body = (
      <div className="ui-video-grid" aria-busy="true" aria-label="Videos (loading)">
        {Array.from({ length: SKELETON_CARDS }).map((_, i) => (
          <VideoCardSkeleton key={i} />
        ))}
      </div>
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
      <EmptyPanel
        icon={IconFilterOff}
        title="No videos match these filters."
        description="Try a different search or type, or clear the filters to see every video again."
        action={
          <Button variant="default" onClick={resetFilters}>
            Clear filters
          </Button>
        }
      />
    ) : (
      <EmptyPanel
        icon={IconBrandYoutube}
        title="No videos yet."
        description="Find new videos reads your YouTube sources, saves the newest videos and Shorts with their subtitles, and writes a summary of each."
        action={
          <Button variant="default" onClick={findNewVideos} loading={running}>
            Find new videos
          </Button>
        }
      />
    );
  } else {
    body = (
      <div className="ui-video-grid" aria-label="Videos" data-loading={loading || undefined}>
        {items.map((v) => (
          <VideoCard key={v.id} video={v} />
        ))}
      </div>
    );
  }

  const summaryParts = [
    industry,
    KIND_PHRASE[kind],
    debouncedSearch ? `matching “${debouncedSearch}”` : null,
    "newest upload first",
  ].filter(Boolean) as string[];

  const runDetails =
    lastRun && (lastRun.warnings.length > 0 || lastRun.skipped_sources.length > 0 || lastRun.status === "failed")
      ? lastRun
      : null;

  return (
    <>
      <PageHeader
        icon={IconBrandYoutube}
        eyebrow="Create"
        title="Videos"
        description="Videos and Shorts from your YouTube sources, each with a summary written from its subtitles. Topics are made from blogs only, never from videos."
        actions={
          <div className="ui-video-run-controls">
            <Select
              aria-label="How many new videos to find"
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
              onClick={findNewVideos}
              loading={running}
            >
              Find new videos
            </Button>
          </div>
        }
      />
      <PageBody>
        {runDetails && (
          <Notice
            tone={runDetails.status === "failed" ? "error" : "warning"}
            title={runDetails.message}
            action={
              <Button
                variant="subtle"
                leftSection={<IconX size={16} stroke={1.75} aria-hidden="true" />}
                onClick={() => setLastRun(null)}
              >
                Dismiss
              </Button>
            }
            details={
              runDetails.warnings.length + runDetails.skipped_sources.length > 0 ? (
                <ul className="ui-video-run-details">
                  {runDetails.warnings.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                  {runDetails.skipped_sources.map((s) => (
                    <li key={s.url}>
                      {s.category} couldn't be read: {s.reason}
                    </li>
                  ))}
                </ul>
              ) : undefined
            }
          >
            {runDetails.status === "failed" ? "Nothing was saved." : "Some videos need a look."}
          </Notice>
        )}

        <TableCard
          title="All videos"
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
              placeholder="Search title, summary or channel"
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
              <div className="ui-topics-field">
                <span className="ui-field-label" id="videos-kind-label">
                  Type
                </span>
                <SegmentedControl
                  aria-labelledby="videos-kind-label"
                  value={kind}
                  onChange={(v) => changeKind(v as api.VideoKind)}
                  data={[
                    { value: "all", label: "All" },
                    { value: "video", label: "Videos" },
                    { value: "short", label: "Shorts" },
                  ]}
                />
              </div>
            </div>
          }
          footer={
            total > 0 ? (
              <>
                <span className="ui-topics-footer-range" aria-live="polite">
                  Showing {rangeFrom}–{rangeTo} of {total} {total === 1 ? "video" : "videos"}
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
    </>
  );
}
