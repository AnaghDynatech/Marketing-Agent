import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button, SegmentedControl, Table } from "@mantine/core";
import { useLocalStorage } from "@mantine/hooks";
import {
  IconArrowRight,
  IconCalendar,
  IconLayoutKanban,
  IconList,
  IconBrandLinkedin,
  IconFileText,
  IconFilterOff,
  IconMoodEmpty,
  IconRefresh,
  IconTrash,
  IconWorld,
  type Icon,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { formatDate, formatDateTime } from "../lib/format";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { TableCard } from "../components/ui/TableCard";
import { FilterPills } from "../components/ui/FilterPills";
import { StatusChip } from "../components/ui/StatusChip";
import { APPROVED_STATUSES, canRemoveFromLinkedIn, reviewStagesFor } from "../lib/status";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { IconButton } from "../components/ui/IconButton";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { Chip } from "../components/ui/Chip";

// "approved" groups Ready to post / Scheduled / Posted: those posts live on the Approved page.
type StatusFilter = "" | "Drafting" | "Awaiting approval" | "Marketing approval" | "Director approval" | "approved";

const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
  { value: "", label: "All" },
  { value: "Drafting", label: "Drafting" },
  { value: "Awaiting approval", label: "Awaiting approval" },
  { value: "Marketing approval", label: "Marketing approval" },
  { value: "Director approval", label: "Director approval" },
  { value: "approved", label: "Approved" },
];

const matchesFilter = (status: string, filter: StatusFilter) =>
  !filter || (filter === "approved" ? (APPROVED_STATUSES as readonly string[]).includes(status) : status === filter);

const PLATFORM_ICON: Record<string, Icon> = {
  LinkedIn: IconBrandLinkedin,
};

type ContentView = "board" | "list";

// Each version is reviewed on its own. Drafting holds the posts with no version requested yet; once a version is
// requested it has its own card, "<topic> V2", in the column for where it is, and several versions of one post can
// be in different columns. A version card can be dragged one step forward: Awaiting approval -> Marketing approval
// submits it for review, Marketing approval -> Director approval approves it at Marketing (Marketing Head or
// Admin). Versions are requested on the post's page. Once the Director approves, the post leaves the
// board and shows on the Approved page, ready to post.
const BOARD_COLUMNS: { status: Exclude<StatusFilter, "" | "approved">; tone: string; hint: string; empty: string }[] = [
  { status: "Drafting", tone: "neutral", hint: "No version requested yet", empty: "No drafts." },
  { status: "Awaiting approval", tone: "warning", hint: "Requested, waiting to be submitted", empty: "Nothing waiting to be submitted." },
  { status: "Marketing approval", tone: "warning", hint: "Marketing is reviewing", empty: "Nothing with Marketing." },
  { status: "Director approval", tone: "info", hint: "The Director is reviewing", empty: "Nothing with the Director." },
];

// The one forward step a card can be dragged to, by the column it is in.
const NEXT_COLUMN: Record<string, string> = {
  "Awaiting approval": "Marketing approval",
  "Marketing approval": "Director approval",
};

/** One card on the board / row in the list: a post with no version in review (Drafting, or approved), or one
 * version in review. */
type ContentItem = {
  key: string;
  post: api.ContentPostSummary;
  status: string;
  /** Set for a version card: the version in review and its platform. */
  version: { number: number; platform: string } | null;
};

/** "<topic> V2" for a version card, the topic for a post card. */
const itemTitle = (item: ContentItem) =>
  `${item.post.topic_name ?? "(topic removed)"}${item.version ? ` V${item.version.number}` : ""}`;

function contentItems(posts: api.ContentPostSummary[]): ContentItem[] {
  const items: ContentItem[] = [];
  for (const post of posts) {
    // The post itself shows while none of its versions is requested (Drafting) and once one is approved.
    if (post.status === "Drafting" || (APPROVED_STATUSES as readonly string[]).includes(post.status)) {
      items.push({ key: `post-${post.id}`, post, status: post.status, version: null });
    }
    for (const pp of post.platforms) {
      for (const rv of pp.review_versions ?? []) {
        items.push({
          key: `post-${post.id}-${pp.platform}-v${rv.version_number}`,
          post,
          status: rv.status,
          version: { number: rv.version_number, platform: pp.platform },
        });
      }
    }
  }
  return items;
}

type PostsLoad = { posts: api.ContentPostSummary[] | null; error: string | null };

const POSTS_SHOWN: api.ContentPostFilters = { industry: "IT" };

async function fetchPosts(): Promise<PostsLoad> {
  try {
    return { posts: await api.listContentPosts(POSTS_SHOWN), error: null };
  } catch (err) {
    return { posts: null, error: err instanceof ApiError ? err.message : "Failed to load posts." };
  }
}

export default function Content() {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("");
  // The browser's copy shows at once; the effect below asks the server for the newest posts.
  const [posts, setPosts] = useState(() => api.peekContentPosts(POSTS_SHOWN)?.data ?? null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [deletingPost, setDeletingPost] = useState<api.ContentPostSummary | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [view, setView] = useLocalStorage<ContentView>({ key: "ma-content-view", defaultValue: "board" });
  const { user } = useAuth();
  const canApproveAtMarketing = reviewStagesFor(user?.role).includes("marketing");
  // A post that is on LinkedIn only a Marketing Head, Director or Admin can delete (the server checks the same).
  const mayDelete = (post: api.ContentPostSummary) => !post.on_linkedin || canRemoveFromLinkedIn(user?.role);
  const [dragging, setDragging] = useState<ContentItem | null>(null);
  const [overColumn, setOverColumn] = useState<string | null>(null);
  const [pendingMove, setPendingMove] = useState<{ item: ContentItem; to: string } | null>(null);
  const [moveBusy, setMoveBusy] = useState(false);

  const applyPosts = useCallback((loaded: PostsLoad) => {
    if (loaded.error) {
      notify.error({ title: "Could not load content", message: loaded.error });
    } else {
      setPosts(loaded.posts);
    }
    setLoadError(loaded.error);
    setLoading(false);
  }, []);

  useEffect(() => {
    fetchPosts().then(applyPosts);
  }, [applyPosts]);

  function refresh() {
    setLoading(true);
    fetchPosts().then(applyPosts);
  }

  async function handleDeletePost(postId: number) {
    if (!token) return;
    setDeleteBusy(true);
    try {
      await api.deleteContentPost(token, postId);
      notify.neutral({ title: "Post deleted", message: "All its versions were removed." });
      setDeletingPost(null);
      refresh();
    } catch (err) {
      notify.error({
        title: "Could not delete this post",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setDeleteBusy(false);
    }
  }

  // Only version cards move. Anyone can submit a requested version; only a Marketing Head or Admin can approve
  // at Marketing.
  const canDrag = (item: ContentItem) =>
    item.version !== null &&
    (item.status === "Awaiting approval" ||
      (item.status === "Marketing approval" && canApproveAtMarketing));

  function endDrag() {
    setDragging(null);
    setOverColumn(null);
  }

  // Does what the drop means for that one version: submit it for review, or approve it at Marketing. The server
  // still decides (for example when another version is already approved), and its sentence is shown as it is.
  async function handleMove(item: ContentItem) {
    if (!token || !item.version) return;
    const { post, version } = item;
    const label = itemTitle(item);
    setMoveBusy(true);
    try {
      if (item.status === "Awaiting approval") {
        await api.submitForReview(token, post.id, version.platform, version.number);
        notify.success({ title: "Submitted for review", message: `"${label}" is now with Marketing.` });
      } else {
        const detail = await api.getContentPost(post.id);
        const open = detail.platforms
          .find((pp) => pp.platform === version.platform)
          ?.reviews.find((r) => r.stage === "marketing" && r.status === "pending" && r.version_number === version.number);
        if (!open) throw new ApiError(409, `"${label}" isn't waiting for a Marketing review any more.`);
        await api.approveRequest(token, open.id);
        notify.success({ title: "Approved at Marketing", message: `"${label}" is now with the Director.` });
      }
    } catch (err) {
      notify.error({
        title: "Could not move this version",
        message: err instanceof ApiError ? (err.detail ?? err.message) : "Please try again.",
      });
    } finally {
      setMoveBusy(false);
      setPendingMove(null);
      refresh();
    }
  }

  const allPosts = posts ?? [];
  const items = contentItems(allPosts);
  const filteredItems = items.filter((item) => matchesFilter(item.status, statusFilter));
  const countFor = (value: StatusFilter) => items.filter((item) => matchesFilter(item.status, value)).length;
  const approvedCount = allPosts.filter((p) => matchesFilter(p.status, "approved")).length;
  const filterLabel = STATUS_FILTERS.find((f) => f.value === statusFilter)?.label ?? "";
  const showSkeleton = loading && posts === null;

  let body;
  if (view === "board" && !(loadError && posts === null) && (showSkeleton || allPosts.length > 0)) {
    // Approved posts are not on the board, so the board's own total is what its columns hold.
    body = (
      <div className="ui-board" aria-busy={showSkeleton || undefined}>
        {BOARD_COLUMNS.map((col) => {
          const colItems = items.filter((item) => item.status === col.status);
          const headingId = `board-col-${col.status.replace(/\s+/g, "-").toLowerCase()}`;
          const isTarget = dragging !== null && NEXT_COLUMN[dragging.status] === col.status;
          return (
            <section
              key={col.status}
              className="ui-board-col"
              data-tone={col.tone}
              data-drop={isTarget ? (overColumn === col.status ? "over" : "ready") : undefined}
              aria-labelledby={headingId}
              onDragOver={(e) => {
                if (!isTarget) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = "move";
                setOverColumn(col.status);
              }}
              onDragLeave={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                  setOverColumn((c) => (c === col.status ? null : c));
                }
              }}
              onDrop={(e) => {
                if (!isTarget || !dragging) return;
                e.preventDefault();
                setPendingMove({ item: dragging, to: col.status });
                endDrag();
              }}
            >
              <header className="ui-board-col-head">
                <span className="ui-board-dot" aria-hidden="true" />
                <h2 id={headingId} className="ui-board-col-title">
                  {col.status}
                </h2>
                {!showSkeleton && (
                  <Chip label={`${colItems.length} ${col.status === "Drafting" ? "posts" : "versions"}`}>{colItems.length}</Chip>
                )}
                <span className="ui-board-col-hint">{col.hint}</span>
              </header>
              {showSkeleton ? (
                <ul className="ui-board-list" aria-hidden="true">
                  {Array.from({ length: 2 }).map((_, i) => (
                    <li key={i}>
                      <BoardCardSkeleton />
                    </li>
                  ))}
                </ul>
              ) : colItems.length === 0 ? (
                <p className="ui-board-empty">{col.empty}</p>
              ) : (
                <ul className="ui-board-list">
                  {colItems.map((item) => (
                    <li key={item.key}>
                      <BoardCard
                        item={item}
                        draggable={canDrag(item) && !moveBusy}
                        dragging={dragging?.key === item.key}
                        busy={moveBusy && pendingMove?.item.key === item.key}
                        onDragStart={() => setDragging(item)}
                        onDragEnd={endDrag}
                        onDelete={mayDelete(item.post) ? () => setDeletingPost(item.post) : undefined}
                      />
                    </li>
                  ))}
                </ul>
              )}
            </section>
          );
        })}
      </div>
    );
  } else if (showSkeleton) {
    body = (
      <Table aria-busy="true" aria-label="Posts (loading)">
        <PostsHead />
        <Table.Tbody>
          {Array.from({ length: 6 }).map((_, i) => (
            <Table.Tr key={i} aria-hidden="true">
              <Table.Td>
                <span className="ui-sk ui-sk-text ui-row-title">Enterprise voice agents with a long title</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Awaiting approval</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">LinkedIn · Approved</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">27 Nov 2026</span>
              </Table.Td>
              <Table.Td className="ui-cell-actions">
                <span className="ui-sk ui-sk-text">Del</span>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  } else if (loadError && posts === null) {
    body = (
      <div className="ui-table-card-pad">
        <Notice
          tone="error"
          action={
            <Button
              variant="default"
              leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
              onClick={refresh}
            >
              Retry
            </Button>
          }
        >
          Couldn't load posts. {loadError}
        </Notice>
      </div>
    );
  } else if (allPosts.length === 0) {
    body = (
      <EmptyPanel
        card={view === "board"}
        icon={IconMoodEmpty}
        title="No posts yet."
        description="Select topics on the Topics page and send them to the Content Agent."
        action={
          <Button
            component={Link}
            to="/topics"
            variant="default"
            rightSection={<IconArrowRight size={16} stroke={1.75} aria-hidden="true" />}
          >
            Go to Topics
          </Button>
        }
      />
    );
  } else if (filteredItems.length === 0) {
    body = (
      <EmptyPanel
        icon={IconFilterOff}
        title={`No ${filterLabel.toLowerCase()} posts.`}
        action={
          <Button variant="default" onClick={() => setStatusFilter("")}>
            Show all posts
          </Button>
        }
      />
    );
  } else {
    body = (
      <Table highlightOnHover aria-label="Posts">
        <PostsHead />
        <Table.Tbody>
          {filteredItems.map((item) => {
            const { post } = item;
            const href = `/content/posts/${post.id}`;
            // A version row names only its own platform; a post row lists every platform with its status.
            const platforms = item.version ? [] : post.platforms;
            const VersionPlatformIcon = item.version ? (PLATFORM_ICON[item.version.platform] ?? IconWorld) : null;
            return (
              <Table.Tr key={item.key} className="ui-row-link" onClick={() => navigate(href)}>
                <Table.Td>
                  <Link
                    to={href}
                    className="ui-row-title"
                    data-missing={post.topic_name ? undefined : true}
                    onClick={(e) => e.stopPropagation()}
                  >
                    {itemTitle(item)}
                  </Link>
                </Table.Td>
                <Table.Td>
                  <StatusChip kind="post" value={item.status} />
                </Table.Td>
                <Table.Td>
                  <div className="ui-row-chips">
                    {item.version && VersionPlatformIcon ? (
                      <span className="ui-platform">
                        <VersionPlatformIcon size={16} stroke={1.75} aria-hidden="true" />
                        {item.version.platform}
                      </span>
                    ) : platforms.length === 0 ? (
                      <span className="ui-cell-muted">—</span>
                    ) : (
                      platforms.map((pp) => {
                        const PlatformIcon = PLATFORM_ICON[pp.platform] ?? IconWorld;
                        return (
                          <span className="ui-platform" key={pp.platform}>
                            <PlatformIcon size={16} stroke={1.75} aria-hidden="true" />
                            {pp.platform}
                            <StatusChip kind="post" value={pp.status} withIcon={false} />
                          </span>
                        );
                      })
                    )}
                  </div>
                </Table.Td>
                <Table.Td className="ui-cell-muted" title={formatDateTime(post.created_at)}>
                  {formatDate(post.created_at)}
                </Table.Td>
                <Table.Td className="ui-cell-actions">
                  {mayDelete(post) && (
                    <IconButton
                      label="Delete post"
                      danger
                      onClick={(e) => {
                        e.stopPropagation();
                        setDeletingPost(post);
                      }}
                    >
                      <IconTrash size={18} stroke={1.75} aria-hidden="true" />
                    </IconButton>
                  )}
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    );
  }

  const inReview = items.filter((item) => item.version !== null).length;
  const summary = showSkeleton
    ? "Loading posts…"
    : statusFilter && view === "list"
      ? `${filteredItems.length} of ${items.length} shown`
      : `${allPosts.length} ${allPosts.length === 1 ? "post" : "posts"}, newest first` +
        (inReview > 0 ? `; ${inReview} ${inReview === 1 ? "version is" : "versions are"} requested or in review` : "");
  const approvedNote =
    !showSkeleton && approvedCount > 0 && view === "board" ? (
      <>
        {" "}
        ·{" "}
        <Link to="/approved">
          {approvedCount} approved {approvedCount === 1 ? "post is" : "posts are"} on the Approved page
        </Link>
      </>
    ) : null;

  const viewSwitch = (
    <div className="ui-view-switch" role="group" aria-label="View">
      <SegmentedControl
        value={view}
        onChange={(v) => setView(v as ContentView)}
        data={[
          {
            value: "board",
            label: (
              <span className="ui-segment-label">
                <IconLayoutKanban size={16} stroke={1.75} aria-hidden="true" />
                Board
              </span>
            ),
          },
          {
            value: "list",
            label: (
              <span className="ui-segment-label">
                <IconList size={16} stroke={1.75} aria-hidden="true" />
                List
              </span>
            ),
          },
        ]}
      />
    </div>
  );

  return (
    <>
      <PageHeader
        icon={IconFileText}
        eyebrow="Create"
        title="Content"
        description="Posts drafted by the Content Agent. Open one to review its versions and request one or more for approval."
        refresh={{ label: "Refresh posts", onClick: refresh, loading }}
        actions={viewSwitch}
      />
      <PageBody>
        {view === "board" ? (
          <div className="ui-board-wrap">
            <p className="ui-board-summary" aria-live="polite">
              {summary}
              {approvedNote}
            </p>
            {!showSkeleton && allPosts.length > 0 && (
              <p className="ui-board-hint">
                {items.some(canDrag)
                  ? "Press and hold a version card, drag it one column to the right and release to move it on. "
                  : "No card here can be dragged by you right now. "}
                Request versions on a post's page; each one gets its own card. Anyone can submit a version from
                Awaiting approval; only a Marketing Head or Admin can approve one from Marketing approval, and never one
                of a post they created.
              </p>
            )}
            {body}
          </div>
        ) : (
        <TableCard
          title="Posts"
          busy={loading}
          summary={summary}
          filters={
            <FilterPills
              label="Filter posts by status"
              value={statusFilter}
              onChange={setStatusFilter}
              options={STATUS_FILTERS.map((f) => ({
                ...f,
                count: showSkeleton ? undefined : countFor(f.value),
              }))}
            />
          }
        >
          {body}
        </TableCard>
        )}
      </PageBody>

      <ConfirmDialog
        opened={pendingMove !== null}
        title={pendingMove?.item.status === "Awaiting approval" ? "Submit for review" : "Approve at Marketing"}
        confirmLabel={pendingMove?.item.status === "Awaiting approval" ? "Submit for review" : "Approve"}
        loading={moveBusy}
        onClose={() => !moveBusy && setPendingMove(null)}
        onConfirm={() => pendingMove && handleMove(pendingMove.item)}
      >
        {pendingMove?.item.status === "Awaiting approval"
          ? `Send "${itemTitle(pendingMove.item)}" to Marketing for review? Marketing reviews it first, then the Director.`
          : `Approve "${pendingMove ? itemTitle(pendingMove.item) : "this version"}" at Marketing? It moves on to the Director.`}
      </ConfirmDialog>

      <ConfirmDialog
        opened={deletingPost !== null}
        title="Delete post"
        confirmLabel="Delete post"
        danger
        loading={deleteBusy}
        onClose={() => !deleteBusy && setDeletingPost(null)}
        onConfirm={() => deletingPost && handleDeletePost(deletingPost.id)}
      >
        Delete "{deletingPost?.topic_name ?? "this post"}" and all its versions, including any in review?{" "}
        {deletingPost?.on_linkedin
          ? deletingPost.removable_on_linkedin
            ? "It is deleted on LinkedIn too, with its likes and comments. "
            : "It was posted on LinkedIn by hand, so the app can't delete it there: delete it on LinkedIn yourself. "
          : ""}
        This can't be undone.
      </ConfirmDialog>
    </>
  );
}

function PostsHead() {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th>Topic</Table.Th>
        <Table.Th>Status</Table.Th>
        <Table.Th>Platforms</Table.Th>
        <Table.Th>Created</Table.Th>
        <Table.Th className="ui-cell-actions">
          <span className="sr-only">Actions</span>
        </Table.Th>
      </Table.Tr>
    </Table.Thead>
  );
}

// One card on the board: a post (Drafting) or one version in review ("<topic> V2"). The whole card opens the post
// (the title link is stretched over it).
function BoardCard({
  item,
  draggable,
  dragging,
  busy,
  onDragStart,
  onDragEnd,
  onDelete,
}: {
  item: ContentItem;
  draggable: boolean;
  dragging: boolean;
  busy: boolean;
  onDragStart: () => void;
  onDragEnd: () => void;
  /** Left out when this person may not delete it (it is on LinkedIn). */
  onDelete?: () => void;
}) {
  const { post, version } = item;
  const href = `/content/posts/${post.id}`;
  const platforms = version ? post.platforms.filter((pp) => pp.platform === version.platform) : post.platforms;
  return (
    <article
      className="ui-board-card"
      draggable={draggable || undefined}
      data-draggable={draggable || undefined}
      data-dragging={dragging || undefined}
      aria-busy={busy || undefined}
      onDragStart={(e) => {
        e.dataTransfer.setData("text/plain", item.key);
        e.dataTransfer.effectAllowed = "move";
        onDragStart();
      }}
      onDragEnd={onDragEnd}
    >
      <div className="ui-board-card-top">
        {!version && post.changes_requested && <StatusChip tone="danger" label="Changes requested" />}
        {platforms.length === 0 ? (
          <span className="ui-cell-muted">No platform</span>
        ) : (
          platforms.map((pp) => {
            const PlatformIcon = PLATFORM_ICON[pp.platform] ?? IconWorld;
            return (
              <span className="ui-platform" key={pp.platform}>
                <PlatformIcon size={16} stroke={1.75} aria-hidden="true" />
                {pp.platform}
                {!version && pp.status !== post.status && <StatusChip kind="post" value={pp.status} withIcon={false} />}
              </span>
            );
          })
        )}
      </div>
      <h3 className="ui-board-card-title">
        <Link to={href} draggable={false} className="ui-board-card-link" data-missing={post.topic_name ? undefined : true}>
          {itemTitle(item)}
        </Link>
      </h3>
      <div className="ui-board-card-footer">
        <span className="ui-board-card-date" title={formatDateTime(post.created_at)}>
          <IconCalendar size={14} stroke={1.75} aria-hidden="true" />
          {formatDate(post.created_at)}
        </span>
        {onDelete && (
          <IconButton label="Delete post" danger className="ui-board-card-delete" onClick={onDelete}>
            <IconTrash size={18} stroke={1.75} aria-hidden="true" />
          </IconButton>
        )}
      </div>
    </article>
  );
}

function BoardCardSkeleton() {
  return (
    <div className="ui-board-card">
      <div className="ui-board-card-top">
        <span className="ui-sk ui-sk-text">LinkedIn</span>
      </div>
      <p className="ui-board-card-title">
        <span className="ui-sk ui-sk-text">Enterprise voice agents with a fairly long topic title</span>
      </p>
      <div className="ui-board-card-footer">
        <span className="ui-sk ui-sk-text ui-board-card-date">27 Nov 2026</span>
      </div>
    </div>
  );
}
