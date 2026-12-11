import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Modal, Table, Textarea, Tooltip } from "@mantine/core";
import {
  IconCheck,
  IconClipboardCheck,
  IconEye,
  IconMoodEmpty,
  IconRefresh,
  IconSend,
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
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { IconButton } from "../components/ui/IconButton";
import { Chip } from "../components/ui/Chip";
import { ReviewVersionDialog } from "../components/ReviewVersionDialog";

type Stage = "marketing" | "director";

/** A version under review is named like its card on the Content board: "<topic> V2". */
const versionName = (r: api.ApprovalRequestItem) => `${r.topic_name ?? "(topic removed)"} V${r.version_number}`;
const MAX_COMMENT = 500;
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
  const [items, setItems] = useState<api.ApprovalRequestItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [stage, setStage] = useState<Stage>(stages[0] ?? "marketing");

  // The version shown in the preview dialog (kept after closing so the dialog keeps its content while it animates out).
  const [previewing, setPreviewing] = useState<api.ApprovalRequestItem | null>(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [approving, setApproving] = useState<api.ApprovalRequestItem | null>(null);
  const [rejecting, setRejecting] = useState<api.ApprovalRequestItem | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);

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

  async function handleApprove() {
    if (!token || !approving) return;
    setBusy(true);
    try {
      await api.approveRequest(token, approving.id);
      notify.success(
        approving.stage === "marketing"
          ? { title: "Approved for the Director", message: `"${versionName(approving)}" is now with the Director.` }
          : { title: "Approved", message: `"${versionName(approving)}" is ready to post. Find it on the Approved page.` },
      );
      setApproving(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Could not approve this post",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
      setApproving(null);
      reload();
    } finally {
      setBusy(false);
    }
  }

  async function handleReject() {
    if (!token || !rejecting) return;
    if (!comment.trim()) {
      notify.warning({ title: "Add a comment", message: "Tell the creator what to change." });
      return;
    }
    setBusy(true);
    try {
      await api.rejectRequest(token, rejecting.id, comment.trim());
      notify.neutral({
        title: "Sent back",
        message: `"${versionName(rejecting)}" is back with ${rejecting.requested_by}, with your comment.`,
      });
      setRejecting(null);
      setComment("");
      reload();
    } catch (err) {
      notify.error({
        title: "Could not send this back",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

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
                  {r.review_blocked ? (
                    <span className="ui-review-blocked" title={r.review_blocked}>
                      Your own post
                    </span>
                  ) : (
                    <>
                      <Button variant="default" onClick={() => { setRejecting(r); setComment(""); }}>
                        Request changes
                      </Button>
                      <Tooltip label={r.approve_blocked} disabled={!r.approve_blocked} multiline w={280}>
                        <span>
                          <Button
                            leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />}
                            disabled={!!r.approve_blocked}
                            onClick={() => setApproving(r)}
                          >
                            Approve
                          </Button>
                        </span>
                      </Tooltip>
                    </>
                  )}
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
          setApproving(r);
        }}
        onRequestChanges={(r) => {
          setPreviewOpen(false);
          setRejecting(r);
          setComment("");
        }}
      />

      <ConfirmDialog
        opened={approving !== null}
        title={approving?.stage === "director" ? "Approve and make it ready to post?" : "Approve and send to the Director?"}
        confirmLabel="Approve"
        loading={busy}
        onClose={() => !busy && setApproving(null)}
        onConfirm={handleApprove}
      >
        {approving?.stage === "director"
          ? `"${approving ? versionName(approving) : "This version"}" becomes ready to post. Anyone can then post it or schedule it.`
          : `"${approving ? versionName(approving) : "This version"}" goes to the Director for the final approval.`}
      </ConfirmDialog>

      <Modal opened={rejecting !== null} onClose={() => !busy && setRejecting(null)} title="Request changes" size={520} centered>
        <p className="ui-dialog-lede">
          "{rejecting ? versionName(rejecting) : "This version"}" goes back to {rejecting?.requested_by}, who can edit it or
          request it again. Other versions of the post keep their reviews.
        </p>
        <div className="ui-counted">
          <Textarea
            label="What should change?"
            placeholder="e.g. Shorten the hook and drop the second paragraph."
            rows={4}
            maxLength={MAX_COMMENT}
            value={comment}
            onChange={(e) => setComment(e.currentTarget.value)}
            required
            data-autofocus
          />
          <span className="ui-field-count" aria-hidden="true">
            {comment.length} / {MAX_COMMENT}
          </span>
        </div>
        <div className="ui-dialog-footer">
          <p className="ui-dialog-footer-note">The creator sees your comment.</p>
          <Button variant="default" onClick={() => setRejecting(null)} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant="danger"
            loading={busy}
            disabled={!comment.trim()}
            leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />}
            onClick={handleReject}
          >
            Send back
          </Button>
        </div>
      </Modal>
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
