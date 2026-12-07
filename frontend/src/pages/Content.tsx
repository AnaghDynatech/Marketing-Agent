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
import { APPROVED_STATUSES } from "../lib/status";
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

// Board columns follow the post status the review workflow sets; posts move between them on their
// own (choose -> submit -> Marketing -> Director), so there is no drag. Once the Director approves,
// a post leaves the board and shows on the Approved page, ready to post.
const BOARD_COLUMNS: { status: Exclude<StatusFilter, "" | "approved">; tone: string; hint: string; empty: string }[] = [
  { status: "Drafting", tone: "neutral", hint: "No version chosen yet", empty: "No drafts." },
  { status: "Awaiting approval", tone: "warning", hint: "Chosen, waiting to be submitted", empty: "Nothing waiting to be submitted." },
  { status: "Marketing approval", tone: "warning", hint: "Marketing is reviewing", empty: "Nothing with Marketing." },
  { status: "Director approval", tone: "info", hint: "The Director is reviewing", empty: "Nothing with the Director." },
];

type PostsLoad = { posts: api.ContentPostSummary[] | null; error: string | null };

async function fetchPosts(): Promise<PostsLoad> {
  try {
    return { posts: await api.listContentPosts({ industry: "IT" }), error: null };
  } catch (err) {
    return { posts: null, error: err instanceof ApiError ? err.message : "Failed to load posts." };
  }
}

export default function Content() {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("");
  const [posts, setPosts] = useState<api.ContentPostSummary[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [deletingPost, setDeletingPost] = useState<api.ContentPostSummary | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [view, setView] = useLocalStorage<ContentView>({ key: "ma-content-view", defaultValue: "board" });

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

  const allPosts = posts ?? [];
  const filteredPosts = allPosts.filter((p) => matchesFilter(p.status, statusFilter));
  const countFor = (value: StatusFilter) => allPosts.filter((p) => matchesFilter(p.status, value)).length;
  const approvedCount = countFor("approved");
  const filterLabel = STATUS_FILTERS.find((f) => f.value === statusFilter)?.label ?? "";
  const showSkeleton = loading && posts === null;

  let body;
  if (view === "board" && !(loadError && posts === null) && (showSkeleton || allPosts.length > 0)) {
    // Approved posts are not on the board, so the board's own total is what its columns hold.
    body = (
      <div className="ui-board" aria-busy={showSkeleton || undefined}>
        {BOARD_COLUMNS.map((col) => {
          const colPosts = allPosts.filter((p) => p.status === col.status);
          const headingId = `board-col-${col.tone}`;
          return (
            <section key={col.status} className="ui-board-col" data-tone={col.tone} aria-labelledby={headingId}>
              <header className="ui-board-col-head">
                <span className="ui-board-dot" aria-hidden="true" />
                <h2 id={headingId} className="ui-board-col-title">
                  {col.status}
                </h2>
                {!showSkeleton && <Chip label={`${colPosts.length} posts`}>{colPosts.length}</Chip>}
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
              ) : colPosts.length === 0 ? (
                <p className="ui-board-empty">{col.empty}</p>
              ) : (
                <ul className="ui-board-list">
                  {colPosts.map((post) => (
                    <li key={post.id}>
                      <BoardCard post={post} onDelete={() => setDeletingPost(post)} />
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
  } else if (filteredPosts.length === 0) {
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
          {filteredPosts.map((post) => {
            const href = `/content/posts/${post.id}`;
            return (
              <Table.Tr key={post.id} className="ui-row-link" onClick={() => navigate(href)}>
                <Table.Td>
                  <Link
                    to={href}
                    className="ui-row-title"
                    data-missing={post.topic_name ? undefined : true}
                    onClick={(e) => e.stopPropagation()}
                  >
                    {post.topic_name ?? "(topic removed)"}
                  </Link>
                </Table.Td>
                <Table.Td>
                  <StatusChip kind="post" value={post.status} />
                </Table.Td>
                <Table.Td>
                  <div className="ui-row-chips">
                    {post.platforms.length === 0 ? (
                      <span className="ui-cell-muted">—</span>
                    ) : (
                      post.platforms.map((pp) => {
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
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    );
  }

  const summary = showSkeleton
    ? "Loading posts…"
    : statusFilter && view === "list"
      ? `${filteredPosts.length} of ${allPosts.length} posts`
      : `${allPosts.length} ${allPosts.length === 1 ? "post" : "posts"}, newest first`;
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
        description="Posts drafted by the Content Agent. Open one to review its versions and choose one."
        actions={viewSwitch}
      />
      <PageBody>
        {view === "board" ? (
          <div className="ui-board-wrap">
            <p className="ui-board-summary" aria-live="polite">
              {summary}
              {approvedNote}
            </p>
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
        opened={deletingPost !== null}
        title="Delete post"
        confirmLabel="Delete post"
        danger
        loading={deleteBusy}
        onClose={() => !deleteBusy && setDeletingPost(null)}
        onConfirm={() => deletingPost && handleDeletePost(deletingPost.id)}
      >
        Delete this post and all its versions? This can't be undone.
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

// One post on the board: the whole card opens the post (the title link is stretched over it).
function BoardCard({ post, onDelete }: { post: api.ContentPostSummary; onDelete: () => void }) {
  const href = `/content/posts/${post.id}`;
  return (
    <article className="ui-board-card">
      <div className="ui-board-card-top">
        {post.changes_requested && <StatusChip tone="danger" label="Changes requested" />}
        {post.platforms.length === 0 ? (
          <span className="ui-cell-muted">No platform</span>
        ) : (
          post.platforms.map((pp) => {
            const PlatformIcon = PLATFORM_ICON[pp.platform] ?? IconWorld;
            return (
              <span className="ui-platform" key={pp.platform}>
                <PlatformIcon size={16} stroke={1.75} aria-hidden="true" />
                {pp.platform}
                {pp.status !== post.status && <StatusChip kind="post" value={pp.status} withIcon={false} />}
              </span>
            );
          })
        )}
      </div>
      <h3 className="ui-board-card-title">
        <Link to={href} className="ui-board-card-link" data-missing={post.topic_name ? undefined : true}>
          {post.topic_name ?? "(topic removed)"}
        </Link>
      </h3>
      <div className="ui-board-card-footer">
        <span className="ui-board-card-date" title={formatDateTime(post.created_at)}>
          <IconCalendar size={14} stroke={1.75} aria-hidden="true" />
          {formatDate(post.created_at)}
        </span>
        <IconButton label="Delete post" danger className="ui-board-card-delete" onClick={onDelete}>
          <IconTrash size={18} stroke={1.75} aria-hidden="true" />
        </IconButton>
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
