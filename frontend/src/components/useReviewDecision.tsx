import { useState } from "react";
import { Button, Modal, Textarea } from "@mantine/core";
import { IconSend } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { useAuth } from "../auth/AuthContext";
import { notify } from "../lib/notify";
import { reviewStagesFor } from "../lib/status";
import { NotInVideoNotice } from "./NotInVideo";
import { ConfirmDialog } from "./ui/ConfirmDialog";

const MAX_COMMENT = 500;

/** The open review a person decides on: one version of a post, or a saved video with its caption. */
export interface ReviewSubject {
  kind: "post" | "video";
  /** The review request's id. */
  id: number;
  stage: api.ReviewStage;
  /** How it is named to people: "<topic> V2", or the video's title. */
  name: string;
  requested_by: string | null;
  /** A video's caption, and its words that aren't from the video (listed before it is approved). */
  caption?: string;
  not_in_video?: api.NotInVideo[];
}

export interface ReviewDecision {
  /** Their role reviews this stage. */
  mayReview: (stage: api.ReviewStage) => boolean;
  /** Asks to confirm, then approves. */
  approve: (subject: ReviewSubject) => void;
  /** Asks what should change, then sends it back. */
  requestChanges: (subject: ReviewSubject) => void;
  /** Goes up each time something was decided, to read lists again. */
  decided: number;
}

// Approve and Request changes for posts and videos, on the Approvals and Video approvals pages and in the chat's
// previews: Approve asks to confirm; Request changes needs a comment, which the creator sees. `onDecided` runs after a
// decision, and after an approval that failed (it may have been reviewed by someone else meanwhile). Render `dialogs`
// once in the page.
export function useReviewDecision(token: string | null, onDecided?: () => void) {
  const { user } = useAuth();
  const stages = reviewStagesFor(user?.role);
  const [approving, setApproving] = useState<ReviewSubject | null>(null);
  const [rejecting, setRejecting] = useState<ReviewSubject | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [decided, setDecided] = useState(0);

  function changed() {
    setDecided((n) => n + 1);
    onDecided?.();
  }

  async function handleApprove() {
    if (!token || !approving) return;
    const { kind, id, stage, name } = approving;
    setBusy(true);
    try {
      await (kind === "post" ? api.approveRequest(token, id) : api.approveVideoReview(token, id));
      notify.success(
        stage === "marketing"
          ? { title: "Approved for the Director", message: `“${name}” is now with the Director.` }
          : {
              title: "Approved",
              message:
                kind === "post"
                  ? `“${name}” is ready to post. Find it on the Approved page.`
                  : `“${name}” is ready to post. It waits on the Saved videos page with its approved caption.`,
            },
      );
    } catch (err) {
      notify.error({
        title: `Could not approve this ${kind}`,
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setApproving(null);
      setBusy(false);
      changed();
    }
  }

  async function handleReject() {
    if (!token || !rejecting || !comment.trim()) return;
    const { kind, id, name, requested_by } = rejecting;
    setBusy(true);
    try {
      await (kind === "post" ? api.rejectRequest(token, id, comment.trim()) : api.rejectVideoReview(token, id, comment.trim()));
      notify.neutral({
        title: "Sent back",
        message: `“${name}” is back with ${requested_by ?? "the creator"}, with your comment.`,
      });
      setRejecting(null);
      setComment("");
      changed();
    } catch (err) {
      // The dialog stays open, so the comment isn't lost.
      notify.error({
        title: "Could not send this back",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  const video = approving?.kind === "video";
  const dialogs = (
    <>
      <ConfirmDialog
        opened={approving !== null}
        title={approving?.stage === "director" ? "Approve and make it ready to post?" : "Approve and send to the Director?"}
        confirmLabel="Approve"
        loading={busy}
        onClose={() => !busy && setApproving(null)}
        onConfirm={() => void handleApprove()}
        details={
          approving?.caption !== undefined && (
            <NotInVideoNotice text={approving.caption} marks={approving.not_in_video} before="approve" />
          )
        }
      >
        {approving?.stage === "director"
          ? `“${approving.name}” becomes ready to post${video ? " with this caption" : ""}. Anyone can then post it or schedule it.`
          : `“${approving?.name ?? "This one"}” goes to the Director for the final approval${video ? ", with this caption" : ""}.`}
      </ConfirmDialog>

      <Modal opened={rejecting !== null} onClose={() => !busy && setRejecting(null)} title="Request changes" size={520} centered>
        <p className="ui-dialog-lede">
          “{rejecting?.name ?? "This one"}” goes back to {rejecting?.requested_by ?? "the creator"}, who can{" "}
          {rejecting?.kind === "video"
            ? "edit the caption or have AI write it again, then send it again."
            : "edit it or request it again. Other versions of the post keep their reviews."}
        </p>
        <div className="ui-counted">
          <Textarea
            label="What should change?"
            placeholder={
              rejecting?.kind === "video"
                ? "e.g. Name the product in the first line and drop the last hashtag."
                : "e.g. Shorten the hook and drop the second paragraph."
            }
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
            onClick={() => void handleReject()}
          >
            Send back
          </Button>
        </div>
      </Modal>
    </>
  );

  const decision: ReviewDecision = {
    mayReview: (stage) => stages.includes(stage),
    approve: setApproving,
    requestChanges: (subject) => {
      setComment("");
      setRejecting(subject);
    },
    decided,
  };
  return { decision, dialogs };
}
