import { useEffect, useMemo, useState } from "react";
import { Button, Select, Table } from "@mantine/core";
import { IconChartBar, IconMessageChatbot, IconRefresh, IconSelector, IconUser } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { formatDate, formatDateTime, formatRelative } from "../lib/format";
import type { Copy } from "../lib/cache";
import { roleLabel } from "../lib/status";
import { useKeptList } from "../lib/useKeptList";
import { Avatar } from "../components/ui/Avatar";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { PaginationBar } from "../components/ui/PaginationBar";
import { StatusChip } from "../components/ui/StatusChip";
import { SummaryBanner, SummaryBannerSkeleton } from "../components/ui/SummaryBanner";
import { TableCard } from "../components/ui/TableCard";

type Range = "7" | "30" | "90";
const EVERYONE = "all";
const numbers = new Intl.NumberFormat("en-IN");
const BANNER_METRICS = ["Model calls", "Tokens in", "From the cache", "Tokens out"];
// What a model was used for: the chat itself, writing posts inside an action, the Research and Video Agents run from a chat, describing
// images added to chats.
const USE_LABELS: Record<api.AssistantUsageModel["use"][number], string> = {
  assistant: "The chat",
  posts: "Writing posts",
  research: "Research Agent",
  videos: "Video Agent",
  files: "Reading images",
};

const RUN_STATUS: Record<api.AssistantRunRow["status"], { label: string; tone: "success" | "warning" | "danger" | "info" | "neutral" }> = {
  done: { label: "Answered", tone: "success" },
  waiting_user: { label: "Asked the person", tone: "info" },
  stopped: { label: "Stopped", tone: "neutral" },
  error: { label: "Failed", tone: "danger" },
  running: { label: "Running", tone: "info" },
};

const n = (value: number) => numbers.format(value);
const count = (value: number, one: string, many: string) => `${n(value)} ${value === 1 ? one : many}`;

function took(seconds: number | null): string {
  if (seconds === null) return "—";
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes}m ${String(seconds % 60).padStart(2, "0")}s`;
}

/** Load something for the page: the browser's copy for `filters` at once, then the server's answer. `key` changes when
 * what to load changes. `loadedAt`: when the data arrived (for "22m ago"). */
function useLoad<F extends object, T>(
  filters: F,
  peek: (filters: F) => Copy<T> | null,
  load: ((filters: F) => Promise<T>) | null,
  key: string,
) {
  const [data, setData] = useKeptList(filters, peek);
  const [loadedAt, setLoadedAt] = useState(() => Date.now());
  const [answered, setAnswered] = useState<{ key: string; error: string | null } | null>(null);
  useEffect(() => {
    if (!load) return;
    let cancelled = false;
    load(filters).then(
      (result) => {
        if (cancelled) return;
        setData(result);
        setLoadedAt(Date.now());
        setAnswered({ key, error: null });
      },
      (err) => {
        if (!cancelled) setAnswered({ key, error: err instanceof ApiError ? err.message : "Please try again." });
      },
    );
    return () => {
      cancelled = true;
    };
    // `key` stands for everything `load` uses.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return { data, loadedAt, loading: answered?.key !== key, error: answered?.error ?? null };
}

// What the Assistant costs and does, per person and per model, and its recent replies. Admin only. Numbers only:
// chats stay private to the person who started them, so no chat titles, messages or what the tools read.
export default function AssistantUsage() {
  const { token } = useAuth();
  const [range, setRange] = useState<Range>("7");
  const [person, setPerson] = useState(EVERYONE);
  const [page, setPage] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);
  const days = Number(range);
  const userId = person === EVERYONE ? null : Number(person);

  const usageFilters = useMemo<api.AssistantUsageFilters>(() => ({ days }), [days]);
  const usage = useLoad(
    usageFilters,
    api.peekAssistantUsage,
    token ? (filters) => api.getAssistantUsage(token, filters) : null,
    `${range}|${reloadKey}|${token}`,
  );
  const runsFilters = useMemo<api.AssistantRunsFilters>(() => ({ days, userId, page }), [days, userId, page]);
  const replies = useLoad(
    runsFilters,
    api.peekAssistantRuns,
    token ? (filters) => api.getAssistantRuns(token, filters) : null,
    `${range}|${person}|${page}|${reloadKey}|${token}`,
  );

  const refresh = () => setReloadKey((k) => k + 1);
  const changeRange = (value: Range) => {
    setRange(value);
    setPage(1);
  };
  const since = usage.data ? formatDate(usage.data.since) : null;
  const totals = usage.data?.totals;
  const people = usage.data?.people ?? [];

  let banner;
  if (usage.error && !usage.data) {
    banner = (
      <Notice
        tone="error"
        action={
          <Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />} onClick={refresh}>
            Retry
          </Button>
        }
      >
        Couldn't load the Assistant's usage. {usage.error}
      </Notice>
    );
  } else if (!totals) {
    banner = <SummaryBannerSkeleton icon={IconChartBar} eyebrow={`Last ${days} days`} metricLabels={BANNER_METRICS} />;
  } else {
    banner = (
      <SummaryBanner
        icon={IconChartBar}
        eyebrow={`Last ${days} days`}
        label="Assistant usage in total"
        title={
          totals.replies === 0
            ? "No replies yet"
            : `${count(totals.replies, "reply", "replies")} in ${count(totals.chats, "chat", "chats")} from ${count(totals.people, "person", "people")}`
        }
        caption={`Since ${since} · ${count(totals.posts_made, "post", "posts")} made · ${count(totals.edits, "edit", "edits")} · ${n(totals.submits)} sent for review`}
        metrics={[
          { label: "Model calls", value: <span title={`${n(totals.model_calls)} by the Assistant, ${n(totals.pipeline_calls)} by the agents it ran`}>{n(totals.model_calls + totals.pipeline_calls)}</span> },
          { label: "Tokens in", value: n(totals.input_tokens) },
          { label: "From the cache", value: <span title="Part of the tokens in: read again from the cache, which costs less">{n(totals.cached_tokens)}</span> },
          { label: "Tokens out", value: n(totals.output_tokens) },
        ]}
      />
    );
  }

  const peopleTable =
    usage.data && people.length === 0 ? (
      <EmptyPanel
        compact
        icon={IconMessageChatbot}
        title={`Nobody used the Assistant in the last ${days} days.`}
        description="People's replies show up here once they chat with it. Try a longer time."
      />
    ) : (
      <Table className="ui-usage-table" aria-busy={usage.loading || undefined}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Person</Table.Th>
            <Table.Th className="ui-usage-num">Chats</Table.Th>
            <Table.Th className="ui-usage-num">Replies</Table.Th>
            <Table.Th className="ui-usage-num" title="The Assistant's own calls / the content writer's">
              Model calls
            </Table.Th>
            <Table.Th className="ui-usage-num">Tokens in</Table.Th>
            <Table.Th className="ui-usage-num">Tokens out</Table.Th>
            <Table.Th className="ui-usage-num">Posts made</Table.Th>
            <Table.Th className="ui-usage-num">Edits</Table.Th>
            <Table.Th className="ui-usage-num">Sent for review</Table.Th>
            <Table.Th className="ui-usage-num">Failed</Table.Th>
            <Table.Th>Last used</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {(usage.data ? people : null)?.map((p) => (
            <Table.Tr key={p.user_id}>
              <Table.Td>
                <div className="ui-person">
                  <Avatar name={p.name} size="sm" />
                  <span className="ui-person-text">
                    <span className="ui-person-name">{p.name}</span>
                    <span className="ui-person-detail">{roleLabel(p.role)}</span>
                  </span>
                </div>
              </Table.Td>
              <Table.Td className="ui-usage-num">{n(p.chats)}</Table.Td>
              <Table.Td className="ui-usage-num">{n(p.replies)}</Table.Td>
              <Table.Td className="ui-usage-num">
                {n(p.model_calls)}
                {p.pipeline_calls > 0 && <span className="ui-usage-sub"> + {n(p.pipeline_calls)}</span>}
              </Table.Td>
              <Table.Td className="ui-usage-num" title={`${n(p.cached_tokens)} from the cache`}>
                {n(p.input_tokens)}
              </Table.Td>
              <Table.Td className="ui-usage-num">{n(p.output_tokens)}</Table.Td>
              <Table.Td className="ui-usage-num">{n(p.posts_made)}</Table.Td>
              <Table.Td className="ui-usage-num">{n(p.edits)}</Table.Td>
              <Table.Td className="ui-usage-num">{n(p.submits)}</Table.Td>
              <Table.Td className="ui-usage-num" data-alert={p.errors > 0 || undefined}>
                {n(p.errors)}
              </Table.Td>
              <Table.Td className="ui-cell-muted" title={formatDateTime(p.last_used)}>
                {formatRelative(p.last_used, usage.loadedAt)}
              </Table.Td>
            </Table.Tr>
          )) ??
            [0, 1, 2].map((i) => (
              <Table.Tr key={i} aria-hidden="true">
                <Table.Td>
                  <div className="ui-person">
                    <span className="ui-avatar ui-sk" />
                    <span className="ui-person-text">
                      <span className="ui-person-name ui-sk ui-sk-text">Firstname Lastname</span>
                      <span className="ui-person-detail ui-sk ui-sk-text">Marketing Head</span>
                    </span>
                  </div>
                </Table.Td>
                {Array.from({ length: 9 }, (_, c) => (
                  <Table.Td key={c} className="ui-usage-num">
                    <span className="ui-sk ui-sk-text">1,234</span>
                  </Table.Td>
                ))}
                <Table.Td>
                  <span className="ui-sk ui-sk-text">22m ago</span>
                </Table.Td>
              </Table.Tr>
            ))}
        </Table.Tbody>
      </Table>
    );

  const models = usage.data?.models ?? [];
  const modelsTable =
    usage.data && models.length > 0 ? (
      <TableCard title="Models" summary="Which model did the work: the Assistant's chat, or the content writer inside its actions.">
        <Table className="ui-usage-table">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Model</Table.Th>
              <Table.Th>Used for</Table.Th>
              <Table.Th className="ui-usage-num">Calls</Table.Th>
              <Table.Th className="ui-usage-num">Tokens in</Table.Th>
              <Table.Th className="ui-usage-num">From the cache</Table.Th>
              <Table.Th className="ui-usage-num">Tokens out</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {models.map((m) => (
              <Table.Tr key={m.model}>
                <Table.Td className="ui-usage-model">{m.model}</Table.Td>
                <Table.Td>{m.use.map((u) => USE_LABELS[u]).join(", ")}</Table.Td>
                <Table.Td className="ui-usage-num">{n(m.calls)}</Table.Td>
                <Table.Td className="ui-usage-num">{n(m.input_tokens)}</Table.Td>
                <Table.Td className="ui-usage-num">{n(m.cached_tokens)}</Table.Td>
                <Table.Td className="ui-usage-num">{n(m.output_tokens)}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </TableCard>
    ) : null;

  const items = replies.data?.items ?? [];
  let repliesBody;
  if (replies.error && !replies.data) {
    repliesBody = (
      <div className="ui-table-card-pad">
        <Notice tone="error">Couldn't load the replies. {replies.error}</Notice>
      </div>
    );
  } else if (replies.data && items.length === 0) {
    repliesBody = (
      <EmptyPanel
        compact
        icon={IconMessageChatbot}
        title={person === EVERYONE ? `No replies in the last ${days} days.` : "No replies from this person in this time."}
        description="Each reply the Assistant writes shows up here with what it did and the tokens it used."
      />
    );
  } else {
    repliesBody = (
      <Table className="ui-usage-table" aria-busy={replies.loading || undefined}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>When</Table.Th>
            <Table.Th>Person</Table.Th>
            <Table.Th>What it did</Table.Th>
            <Table.Th className="ui-usage-num">Took</Table.Th>
            <Table.Th className="ui-usage-num">Steps</Table.Th>
            <Table.Th className="ui-usage-num">Tokens in / out</Table.Th>
            <Table.Th>Result</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {(replies.data ? items : null)?.map((r) => {
            const status = RUN_STATUS[r.status] ?? { label: r.status, tone: "neutral" as const };
            return (
              <Table.Tr key={r.id}>
                <Table.Td className="ui-cell-muted" title={formatDateTime(r.started_at)}>
                  {formatRelative(r.started_at, replies.loadedAt)}
                </Table.Td>
                <Table.Td className="ui-usage-person">{r.name}</Table.Td>
                <Table.Td>
                  {r.tools.length > 0 ? (
                    <ul className="ui-usage-tools">
                      {r.tools.map((t) => (
                        <li key={t.name}>
                          {t.name}
                          {t.count > 1 && <span className="ui-usage-sub"> ×{t.count}</span>}
                          {t.failed > 0 && <span className="ui-usage-failed"> ({t.failed} failed)</span>}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <span className="ui-cell-muted">Answered from the chat</span>
                  )}
                </Table.Td>
                <Table.Td className="ui-usage-num">{took(r.seconds)}</Table.Td>
                <Table.Td className="ui-usage-num">
                  {n(r.steps)}
                  {r.pipeline_calls > 0 && (
                    <span className="ui-usage-sub" title="The content writer's model calls inside its actions">
                      {" "}
                      + {n(r.pipeline_calls)}
                    </span>
                  )}
                </Table.Td>
                <Table.Td className="ui-usage-num">
                  {n(r.input_tokens)} / {n(r.output_tokens)}
                </Table.Td>
                <Table.Td>
                  <div className="ui-usage-result">
                    <StatusChip tone={status.tone} label={status.label} />
                    {r.error && (
                      <span className="ui-usage-error" title={r.error}>
                        {r.error}
                      </span>
                    )}
                  </div>
                </Table.Td>
              </Table.Tr>
            );
          }) ??
            [0, 1, 2, 3].map((i) => (
              <Table.Tr key={i} aria-hidden="true">
                <Table.Td>
                  <span className="ui-sk ui-sk-text">22m ago</span>
                </Table.Td>
                <Table.Td>
                  <span className="ui-sk ui-sk-text">Firstname</span>
                </Table.Td>
                <Table.Td>
                  <span className="ui-sk ui-sk-text">Looked up topics</span>
                </Table.Td>
                <Table.Td className="ui-usage-num">
                  <span className="ui-sk ui-sk-text">1m 12s</span>
                </Table.Td>
                <Table.Td className="ui-usage-num">
                  <span className="ui-sk ui-sk-text">3</span>
                </Table.Td>
                <Table.Td className="ui-usage-num">
                  <span className="ui-sk ui-sk-text">12,345 / 678</span>
                </Table.Td>
                <Table.Td>
                  <span className="ui-sk ui-sk-text">Answered</span>
                </Table.Td>
              </Table.Tr>
            ))}
        </Table.Tbody>
      </Table>
    );
  }

  const personName = people.find((p) => String(p.user_id) === person)?.name;
  return (
    <>
      <PageHeader
        icon={IconChartBar}
        eyebrow="Admin"
        title="Assistant usage"
        description="Who uses the Assistant, the tokens it spends (its own and the content writer's while it makes or edits posts), and what it did. Numbers only: chats stay private to the person who started them."
        refresh={{ label: "Refresh the usage", onClick: refresh, loading: usage.loading && usage.data !== null }}
        actions={
          <ChoiceBar
            label="Time"
            value={range}
            onChange={changeRange}
            options={[
              { value: "7", label: "7 days" },
              { value: "30", label: "30 days" },
              { value: "90", label: "90 days" },
            ]}
          />
        }
      />
      <PageBody>
        {((usage.error && usage.data) || (replies.error && replies.data)) && (
          <Notice
            tone="error"
            action={
              <Button variant="default" onClick={refresh} loading={usage.loading || replies.loading}>
                Retry
              </Button>
            }
          >
            Couldn't load the newest usage, so this may be out of date. {usage.error ?? replies.error}
          </Notice>
        )}
        {banner}
        <TableCard
          title="People"
          count={usage.data ? people.length : undefined}
          busy={usage.loading}
          summary="Model calls: the Assistant's own, + the content writer's. Hover a token count to see how much came from the cache."
        >
          {peopleTable}
        </TableCard>
        {modelsTable}
        <TableCard
          title="Replies"
          count={replies.data?.total}
          busy={replies.loading}
          summary={[personName ?? "Everyone", `last ${days} days`, "newest first"].join(" · ")}
          filters={
            <Select
              aria-label="Person"
              data={[
                { value: EVERYONE, label: "Everyone" },
                ...people.map((p) => ({ value: String(p.user_id), label: p.name })),
              ]}
              value={person}
              onChange={(v) => {
                setPerson(v ?? EVERYONE);
                setPage(1);
              }}
              w={220}
              allowDeselect={false}
              leftSection={<IconUser size={18} stroke={1.75} aria-hidden="true" />}
              rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
            />
          }
          footer={
            replies.data && replies.data.total > 0 ? (
              <PaginationBar
                page={page}
                pageSize={replies.data.page_size}
                total={replies.data.total}
                noun="reply"
                plural="replies"
                onChange={setPage}
                inFooter
              />
            ) : undefined
          }
        >
          {repliesBody}
        </TableCard>
      </PageBody>
    </>
  );
}
