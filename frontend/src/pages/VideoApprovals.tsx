import { useCallback, useEffect, useState } from "react";
import { Button, Table } from "@mantine/core";
import { IconCheck, IconEye, IconMovie, IconMoodEmpty, IconPlayerPlayFilled, IconRefresh, IconVideo } from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { formatDateTime, formatDuration, formatRelative, formatTime } from "../lib/format";
import { reviewStagesFor, stageLabel } from "../lib/status";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { TableCard } from "../components/ui/TableCard";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { FreshnessIndicator } from "../components/ui/FreshnessIndicator";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { IconButton } from "../components/ui/IconButton";
import { StatusChip } from "../components/ui/StatusChip";
import VideoPreviewModal from "../components/VideoPreviewModal";
import { DownloadButton } from "../components/DownloadVideoButton";
import { MarkedCaption, NotInVideoNotice } from "../components/NotInVideo";
import { useReviewDecision, type ReviewSubject } from "../components/useReviewDecision";

type Stage = api.ReviewStage;

const subjectOf = (r: api.VideoReviewItem): ReviewSubject => ({
  kind: "video",
  id: r.id,
  stage: r.stage,
  name: r.title,
  requested_by: r.requested_by,
  caption: r.caption,
  not_in_video: r.not_in_video,
});
const POLL_MS = 15_000;

type LoadResult = { items: api.VideoReviewItem[] | null; error: string | null };

async function fetchPending(token: string): Promise<LoadResult> {
  try {
    return { items: await api.listVideoReviews(token, "pending"), error: null };
  } catch (err) {
    return { items: null, error: err instanceof ApiError ? err.message : "Failed to load reviews." };
  }
}

// The Video approvals page: saved videos whose LinkedIn caption waits for a review. Marketing (a Marketing Head or an
// Admin) reviews first, then the Director (a Director or an Admin), their own videos too. Each
// row plays the video (Preview) with its caption as sent; Approve asks to confirm, Request changes needs a comment.
// Words of the caption that aren't from the video are highlighted, and listed in the Preview and before approving.
export default function VideoApprovals() {
  const { token, user } = useAuth();
  const stages = reviewStagesFor(user?.role);
  // The browser's copy shows at once, with the time it was read; the effect below always asks the server.
  const [copy] = useState(() => api.peekVideoReviews("pending"));
  const [items, setItems] = useState(copy?.data ?? null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState(copy?.at ?? null);
  const [stage, setStage] = useState<Stage>(stages[0] ?? "marketing");

  // The video playing in Preview (kept after closing so the dialog keeps its content while it animates out).
  const [previewing, setPreviewing] = useState<api.VideoReviewItem | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [links, setLinks] = useState<{ savedId: number; links: api.SavedVideoLinks } | null>(null);
  const [linksError, setLinksError] = useState<string | null>(null);
  const { decision, dialogs: decisionDialogs } = useReviewDecision(token, reload);

  const applyLoaded = useCallback((result: LoadResult, silent: boolean) => {
    if (result.error) {
      if (!silent) notify.error({ title: "Could not load reviews", message: result.error });
      setLoadError(result.error);
    } else {
      setItems(result.items);
      setLoadError(null);
      setUpdatedAt(new Date());
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    const run = (silent: boolean) =>
      fetchPending(token).then((result) => {
        if (!cancelled) applyLoaded(result, silent);
      });
    run(false);
    const interval = setInterval(() => run(true), POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [token, applyLoaded]);

  function reload() {
    if (!token) return;
    setLoading(true);
    fetchPending(token).then((result) => applyLoaded(result, false));
  }

  async function loadLinks(item: api.VideoReviewItem) {
    if (!token) return;
    setLinksError(null);
    if (links?.savedId === item.saved_video_id) return;
    setLinks(null);
    try {
      setLinks({ savedId: item.saved_video_id, links: await api.getSavedVideoLinks(token, item.saved_video_id) });
    } catch (err) {
      setLinksError(err instanceof ApiError ? err.message : "Please try again.");
    }
  }

  function openPreview(item: api.VideoReviewItem) {
    setPreviewing(item);
    setPreviewOpen(true);
    void loadLinks(item);
  }

  const all = items ?? [];
  const counts: Record<Stage, number> = {
    marketing: all.filter((r) => r.stage === "marketing").length,
    director: all.filter((r) => r.stage === "director").length,
  };
  const rows = all.filter((r) => r.stage === stage);
  const showSkeleton = loading && items === null;

  let body;
  if (showSkeleton) {
    body = (
      <Table className="ui-approvals-table" aria-busy="true" aria-label="Videos waiting for review (loading)">
        <ReviewsHead />
        <Table.Tbody>
          {Array.from({ length: 4 }).map((_, i) => (
            <Table.Tr key={i} aria-hidden="true">
              <Table.Td>
                <div className="ui-video-review-row">
                  <span className="ui-video-review-thumb ui-sk" />
                  <div className="ui-review-post">
                    <span className="ui-sk ui-sk-text">Supplier engagement in Dynamics 365</span>
                    <span className="ui-sk ui-sk-text">A caption that describes the video in a couple of lines.</span>
                  </div>
                </div>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Someone Name</span>
              </Table.Td>
              <Table.Td className="ui-cell-actions">
                <span className="ui-sk ui-sk-button">Approve</span>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  } else if (loadError && items === null) {
    body = (
      <div className="ui-table-card-pad">
        <Notice
          tone="error"
          action={
            <Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />} onClick={reload}>
              Retry
            </Button>
          }
        >
          Couldn't load reviews. {loadError}
        </Notice>
      </div>
    );
  } else if (rows.length === 0) {
    body = (
      <EmptyPanel
        icon={IconMoodEmpty}
        title="No video is waiting for your review."
        description={
          stage === "marketing"
            ? "Videos show up here when someone sends a saved video's caption for approval."
            : "Videos show up here after Marketing approves them."
        }
      />
    );
  } else {
    body = (
      <Table className="ui-approvals-table" highlightOnHover aria-label="Videos waiting for review">
        <ReviewsHead />
        <Table.Tbody>
          {rows.map((r) => (
            <Table.Tr key={r.id}>
              <Table.Td>
                <div className="ui-video-review-row">
                  <button
                    type="button"
                    className="ui-video-review-thumb"
                    onClick={() => openPreview(r)}
                    aria-label={`Preview “${r.title}”`}
                  >
                    <Thumb url={r.poster_url} />
                    <span className="ui-video-review-thumb-length">{formatDuration(r.duration_seconds)}</span>
                  </button>
                  <div className="ui-review-post">
                    <button type="button" className="ui-review-post-title ui-video-review-title-button" onClick={() => openPreview(r)}>
                      {r.title}
                    </button>
                    <MarkedCaption className="ui-review-post-caption" text={r.caption} marks={r.not_in_video} />
                    {r.not_in_video.length > 0 && (
                      <div>
                        <StatusChip tone="warning" label="Not all from the video" />
                      </div>
                    )}
                    <span className="ui-cell-muted">
                      {r.channel}
                      {r.saved_by ? ` · saved by ${r.saved_by}` : ""}
                    </span>
                  </div>
                </div>
              </Table.Td>
              <Table.Td>
                <div className="ui-created" title={`Sent ${formatDateTime(r.requested_at)}`}>
                  <span>{r.requested_by ?? "Unknown"}</span>
                  <span className="ui-created-time">{formatRelative(r.requested_at)}</span>
                </div>
              </Table.Td>
              <Table.Td className="ui-cell-actions">
                <div className="ui-row-actions">
                  <IconButton label={`Preview “${r.title}”`} onClick={() => openPreview(r)}>
                    <IconEye size={20} stroke={1.75} aria-hidden="true" />
                  </IconButton>
                  <Button variant="default" onClick={() => decision.requestChanges(subjectOf(r))}>
                    Request changes
                  </Button>
                  <Button leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />} onClick={() => decision.approve(subjectOf(r))}>
                    Approve
                  </Button>
                </div>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  }

  const previewLinks = previewing && links?.savedId === previewing.saved_video_id ? links.links : null;

  return (
    <>
      <PageHeader
        icon={IconVideo}
        eyebrow="Review"
        title="Video approvals"
        description="Saved videos waiting for your review, each with the LinkedIn caption it will be posted with. Marketing reviews first, then the Director gives the final approval."
        meta={
          <FreshnessIndicator state={updatedAt ? "fresh" : "none"} loading={showSkeleton}>
            {updatedAt ? `Updated ${formatTime(updatedAt, { seconds: true })}` : "Not loaded yet"}
          </FreshnessIndicator>
        }
        refresh={{ label: "Refresh reviews", onClick: reload, loading }}
      />
      <PageBody>
        <TableCard
          title="Videos waiting for review"
          count={showSkeleton ? undefined : rows.length}
          busy={loading}
          summary={
            stages.length === 1
              ? `Your queue: ${stageLabel(stages[0])} review · newest first`
              : "Pick a stage to see what is waiting there · newest first"
          }
          band={
            stages.length > 1 ? (
              <div className="ui-sources-filters">
                <ChoiceBar
                  variant="pills"
                  showCheck={false}
                  label="Review stage"
                  value={stage}
                  onChange={(v) => setStage(v as Stage)}
                  options={stages.map((s) => ({
                    value: s,
                    ariaLabel: `${stageLabel(s)} review, ${counts[s]}`,
                    label: (
                      <>
                        <span className="ui-choice-count" aria-hidden="true">
                          {counts[s]}
                        </span>
                        {stageLabel(s)} review
                      </>
                    ),
                  }))}
                />
              </div>
            ) : undefined
          }
        >
          {body}
        </TableCard>
      </PageBody>

      <VideoPreviewModal
        opened={previewOpen}
        title={previewing?.title ?? ""}
        src={previewLinks ? api.apiUrl(previewLinks.preview_url) : null}
        quality={null}
        loadError={linksError}
        onRetry={() => {
          if (previewing) {
            setLinks(null);
            void loadLinks(previewing);
          }
        }}
        onClose={() => setPreviewOpen(false)}
        details={
          previewing &&
          [formatDuration(previewing.duration_seconds), previewing.channel, previewing.saved_by ? `Saved by ${previewing.saved_by}` : null]
            .filter(Boolean)
            .join(" · ")
        }
        panel={
          previewing && (
            <section className="ui-video-review" aria-label="LinkedIn caption">
              <div className="ui-video-review-head">
                <h3 className="ui-video-review-title">LinkedIn caption</h3>
                <StatusChip kind="video" value={previewing.stage === "marketing" ? "marketing_review" : "director_review"} />
              </div>
              <div className="ui-video-caption">
                <div className="ui-video-caption-text">
                  <MarkedCaption text={previewing.caption} marks={previewing.not_in_video} />
                </div>
                <NotInVideoNotice text={previewing.caption} marks={previewing.not_in_video} before="approve" />
                <p className="ui-video-caption-note">
                  Sent by {previewing.requested_by ?? "someone"} · {formatDateTime(previewing.requested_at)}. Approving it
                  approves this caption as it is; to change it, request changes.
                </p>
              </div>
            </section>
          )
        }
        actions={
          previewing && (
            <>
              <DownloadButton
                links={previewLinks}
                error={linksError}
                onRetry={() => {
                  setLinks(null);
                  void loadLinks(previewing);
                }}
              />
              <Button
                variant="default"
                onClick={() => {
                  setPreviewOpen(false);
                  decision.requestChanges(subjectOf(previewing));
                }}
              >
                Request changes
              </Button>
              <Button
                leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />}
                onClick={() => {
                  setPreviewOpen(false);
                  decision.approve(subjectOf(previewing));
                }}
              >
                Approve
              </Button>
            </>
          )
        }
      />

      {decisionDialogs}
    </>
  );
}

function ReviewsHead() {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th>Video and caption</Table.Th>
        <Table.Th>Sent by</Table.Th>
        <Table.Th className="ui-cell-actions">Actions</Table.Th>
      </Table.Tr>
    </Table.Thead>
  );
}

// A still from the saved video; a plain tile when there is none (or it can't load).
function Thumb({ url }: { url: string | null }) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  if (!url || failedUrl === url) {
    return (
      <span className="ui-video-review-thumb-empty" aria-hidden="true">
        <IconMovie size={20} stroke={1.5} />
      </span>
    );
  }
  return (
    <>
      <img src={api.apiUrl(url)} alt="" loading="lazy" decoding="async" onError={() => setFailedUrl(url)} />
      <span className="ui-video-review-thumb-play" aria-hidden="true">
        <IconPlayerPlayFilled size={16} />
      </span>
    </>
  );
}
