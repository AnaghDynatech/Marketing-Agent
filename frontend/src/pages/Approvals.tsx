import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Table, Tooltip } from "@mantine/core";
import {
  IconCheck,
  IconClipboardCheck,
  IconEye,
  IconMoodEmpty,
  IconRefresh,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { formatDateTime, formatRelative, formatTime } from "../lib/format";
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
import { Chip } from "../components/ui/Chip";
import { ReviewVersionDialog } from "../components/ReviewVersionDialog";
import { useReviewDecision, type ReviewSubject } from "../components/useReviewDecision";

type Stage = "marketing" | "director";

/** A version under review is named like its card on the Content board: "<topic> V2". */
const versionName = (r: api.ApprovalRequestItem) => `${r.topic_name ?? "(topic removed)"} V${r.version_number}`;
const subjectOf = (r: api.ApprovalRequestItem): ReviewSubject => ({
  kind: "post",
  id: r.id,
  stage: r.stage,
  name: versionName(r),
  requested_by: r.requested_by,
});
const POLL_MS = 15_000;

type LoadResult = { items: api.ApprovalRequestItem[] | null; error: string | null };

async function fetchPending(token: string): Promise<LoadResult> {
  try {
    return { items: await api.listApprovalRequests(token, "pending"), error: null };
  } catch (err) {
    return { items: null, error: err instanceof ApiError ? err.message : "Failed to load reviews." };
  }
}

export default function Approvals() {
  const { token, user } = useAuth();
  const stages = reviewStagesFor(user?.role);
  // The browser's copy shows at once, with the time it was read; the effect below always asks the server.
  const [copy] = useState(() => api.peekApprovalRequests("pending"));
  const [items, setItems] = useState(copy?.data ?? null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState(copy?.at ?? null);
  const [stage, setStage] = useState<Stage>(stages[0] ?? "marketing");

  // The version shown in the preview dialog (kept after closing so the dialog keeps its content while it animates out).
  const [previewing, setPreviewing] = useState<api.ApprovalRequestItem | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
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
      <Table className="ui-approvals-table" aria-busy="true" aria-label="Reviews (loading)">
        <ReviewsHead />
        <Table.Tbody>
          {Array.from({ length: 4 }).map((_, i) => (
            <Table.Tr key={i} aria-hidden="true">
              <Table.Td>
                <div className="ui-review-post">
                  <span className="ui-sk ui-sk-text">Enterprise voice agents with Microsoft Foundry</span>
                  <span className="ui-sk ui-sk-text">A caption that describes the post in a couple of lines.</span>
                </div>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">v2</span>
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
            <Button
              variant="default"
              leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
              onClick={reload}
            >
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
        title="Nothing is waiting for your review."
        description={
          stage === "marketing"
            ? "Versions show up here when someone submits one for review."
            : "Versions show up here after Marketing approves them."
        }
      />
    );
  } else {
    body = (
      <Table className="ui-approvals-table" highlightOnHover aria-label="Posts waiting for review">
        <ReviewsHead />
        <Table.Tbody>
          {rows.map((r) => (
            <Table.Tr key={r.id}>
              <Table.Td>
                <div className="ui-review-post">
                  <Link to={`/content/posts/${r.post_id}`} className="ui-review-post-title">
                    {r.topic_name ?? "(topic removed)"} V{r.version_number}
                  </Link>
                  {r.caption && <p className="ui-review-post-caption">{r.caption}</p>}
                </div>
              </Table.Td>
              <Table.Td>
                <div className="ui-row-chips">
                  <Chip>v{r.version_number}</Chip>
                  {r.platform && <span className="ui-cell-muted">{r.platform}</span>}
                </div>
              </Table.Td>
              <Table.Td>
                <div className="ui-created" title={`Submitted ${formatDateTime(r.requested_at)}`}>
                  <span>{r.requested_by}</span>
                  <span className="ui-created-time">{formatRelative(r.requested_at)}</span>
                </div>
              </Table.Td>
              <Table.Td className="ui-cell-actions">
                <div className="ui-row-actions">
                  <IconButton
                    label={`Preview version ${r.version_number}`}
                    onClick={() => {
                      setPreviewing(r);
                      setPreviewOpen(true);
                    }}
                  >
                    <IconEye size={20} stroke={1.75} aria-hidden="true" />
                  </IconButton>
                  <Button variant="default" onClick={() => decision.requestChanges(subjectOf(r))}>
                    Request changes
                  </Button>
                  <Tooltip label={r.approve_blocked} disabled={!r.approve_blocked} multiline w={280}>
                    <span>
                      <Button
                        leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />}
                        disabled={!!r.approve_blocked}
                        onClick={() => decision.approve(subjectOf(r))}
                      >
                        Approve
                      </Button>
                    </span>
                  </Tooltip>
                </div>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  }

  return (
    <>
      <PageHeader
        icon={IconClipboardCheck}
        eyebrow="Review"
        title="Approvals"
        description="Posts waiting for your review. Marketing reviews first, then the Director gives the final approval."
        meta={
          <FreshnessIndicator state={updatedAt ? "fresh" : "none"} loading={showSkeleton}>
            {updatedAt ? `Updated ${formatTime(updatedAt, { seconds: true })}` : "Not loaded yet"}
          </FreshnessIndicator>
        }
        refresh={{ label: "Refresh reviews", onClick: reload, loading }}
      />
      <PageBody>
        <TableCard
          title="Waiting for review"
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

      <ReviewVersionDialog
        request={previewing}
        opened={previewOpen}
        onClose={() => setPreviewOpen(false)}
        onApprove={(r) => {
          setPreviewOpen(false);
          decision.approve(subjectOf(r));
        }}
        onRequestChanges={(r) => {
          setPreviewOpen(false);
          decision.requestChanges(subjectOf(r));
        }}
      />

      {decisionDialogs}
    </>
  );
}

function ReviewsHead() {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th>Post</Table.Th>
        <Table.Th>Version</Table.Th>
        <Table.Th>Submitted by</Table.Th>
        <Table.Th className="ui-cell-actions">Actions</Table.Th>
      </Table.Tr>
    </Table.Thead>
  );
}
