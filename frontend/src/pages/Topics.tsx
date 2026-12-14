import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Checkbox, Modal, Pagination, Popover, SegmentedControl, Select, Table, Tooltip } from "@mantine/core";
import { DatePicker } from "@mantine/dates";
import { useDebouncedValue, useDisclosure } from "@mantine/hooks";
import {
  IconArrowRight,
  IconCalendar,
  IconExternalLink,
  IconEye,
  IconFilterOff,
  IconListDetails,
  IconMoodEmpty,
  IconPencil,
  IconRefresh,
  IconSelector,
  IconSend,
  IconSparkles,
  IconUser,
  IconWorld,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { formatDate, formatTime } from "../lib/format";
import { sourceTypeInfo } from "../lib/sourceType";
import * as api from "../api";
import { ApiError } from "../api";
import GenerateContentModal from "../components/GenerateContentModal";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { TableCard } from "../components/ui/TableCard";
import { SearchField } from "../components/ui/SearchField";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { SelectionBar } from "../components/ui/SelectionBar";
import { IconButton } from "../components/ui/IconButton";
import { Chip } from "../components/ui/Chip";
import { Avatar } from "../components/ui/Avatar";
import { ScoreMeter } from "../components/ui/ScoreMeter";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { CitedText, SourceNumber } from "../components/ui/CitedText";

const INDUSTRIES = ["IT"];
const PAGE_SIZE = 8;
const ALL_SOURCES = "all";

type OriginFilter = "all" | "agent" | "manual";
type CreatedFilter = "any" | "today" | "7d" | "30d" | "custom";
type DateRange = [string | null, string | null];

const CREATED_PHRASE: Record<Exclude<CreatedFilter, "custom">, string | null> = {
  any: null,
  today: "created today",
  "7d": "created in the last 7 days",
  "30d": "created in the last 30 days",
};

// Matches the backend's IST calendar date (research_agent.cache.ist_today),
// not the browser's local timezone, so "today" means the same day here as
// it does in the generated topics' dates.
function todayIST(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}

// "2026-12-04" minus n days, as a calendar date (no time zone involved).
function shiftDays(isoDate: string, days: number): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

function createdRange(created: CreatedFilter, custom: DateRange): DateRange {
  const today = todayIST();
  switch (created) {
    case "today":
      return [today, today];
    case "7d":
      return [shiftDays(today, -6), today];
    case "30d":
      return [shiftDays(today, -29), today];
    case "custom":
      return custom;
    default:
      return [null, null];
  }
}

export default function Topics() {
  const [industry, setIndustry] = useState<string>(INDUSTRIES[0]);
  const [sourceType, setSourceType] = useState<string>(ALL_SOURCES);
  const [origin, setOrigin] = useState<OriginFilter>("all");
  const [search, setSearch] = useState("");
  const [debouncedSearch] = useDebouncedValue(search, 350);
  const [created, setCreated] = useState<CreatedFilter>("7d");
  const [customRange, setCustomRange] = useState<DateRange>([null, null]);
  const [customOpen, setCustomOpen] = useState(false);
  const beforeCustom = useRef<CreatedFilter>("7d");
  const [page, setPage] = useState(1);

  const [data, setData] = useState<api.TopicListResponse | null>(null);
  // Which query the current `data` / `loadError` answer; `loading` is derived from it.
  const [answered, setAnswered] = useState<{ key: string; error: string | null } | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [refreshing, setRefreshing] = useState(false); // the header's Refresh button was used and its load is running
  const [sourceTypeOptions, setSourceTypeOptions] = useState<string[]>([]);

  const [selectedTopic, setSelectedTopic] = useState<api.TopicListItem | null>(null);
  const [detailOpened, { open: openDetail, close: closeDetail }] = useDisclosure(false);

  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [generateOpened, { open: openGenerate, close: closeGenerate }] = useDisclosure(false);
  const [generateTopicIds, setGenerateTopicIds] = useState<number[]>([]);

  const [dateFrom, dateTo] = createdRange(created, customRange);

  const queryKey = [industry, sourceType, origin, debouncedSearch, dateFrom, dateTo, page, reloadKey].join("|");
  const loading = answered?.key !== queryKey;
  const loadError = answered?.error ?? null;

  useEffect(() => {
    let cancelled = false;
    api
      .listTopics({
        industry: industry || undefined,
        source_type: sourceType === ALL_SOURCES ? undefined : sourceType,
        is_own_topic: origin === "all" ? undefined : origin === "manual",
        search: debouncedSearch || undefined,
        date_from: dateFrom ?? undefined,
        date_to: dateTo ?? undefined,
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
        const message = err instanceof ApiError ? err.message : "Failed to load topics.";
        setAnswered({ key: queryKey, error: message });
        setRefreshing(false);
        notify.error({ title: "Could not load topics", message });
      });
    return () => {
      cancelled = true;
    };
  }, [industry, sourceType, origin, debouncedSearch, dateFrom, dateTo, page, reloadKey, queryKey]);

  // Pull the full, unfiltered set to populate the "source" dropdown with whatever values actually
  // exist, instead of a hardcoded guess (again on Refresh, so new kinds of topics show up).
  useEffect(() => {
    api
      .listTopics({ industry: industry || undefined, limit: 500 })
      .then((res) => {
        const unique = Array.from(new Set(res.items.map((t) => t.source_type))).sort();
        setSourceTypeOptions(unique);
      })
      .catch(() => setSourceTypeOptions([]));
  }, [industry, reloadKey]);

  const total = data?.total ?? 0;
  const items = data?.items ?? [];
  const totalPages = useMemo(() => Math.max(1, Math.ceil(total / PAGE_SIZE)), [total]);
  const rangeFrom = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const rangeTo = Math.min(total, (page - 1) * PAGE_SIZE + items.length);

  const hasActiveFilters =
    sourceType !== ALL_SOURCES || origin !== "all" || search !== "" || created !== "any";

  // Every filter change starts again from the first page.
  function changeIndustry(v: string) {
    setIndustry(v);
    setPage(1);
  }
  function changeSource(v: string) {
    setSourceType(v);
    setPage(1);
  }
  function changeOrigin(v: OriginFilter) {
    setOrigin(v);
    setPage(1);
  }
  function changeSearch(v: string) {
    setSearch(v);
    setPage(1);
  }
  function changeCreated(v: CreatedFilter) {
    if (v === "custom") {
      if (created !== "custom") beforeCustom.current = created;
      setCustomOpen(true);
    } else {
      setCustomOpen(false);
    }
    setCreated(v);
    setPage(1);
  }
  function changeCustomRange(range: DateRange) {
    setCustomRange(range);
    setPage(1);
    if (range[0] && range[1]) setCustomOpen(false);
  }
  function closeCustom(open: boolean) {
    setCustomOpen(open);
    // Dismissed without picking both dates: go back to the previous choice.
    if (!open && created === "custom" && !(customRange[0] && customRange[1])) {
      setCreated(beforeCustom.current);
    }
  }
  function resetFilters() {
    setSourceType(ALL_SOURCES);
    setOrigin("all");
    setSearch("");
    setCreated("any");
    setCustomRange([null, null]);
    setCustomOpen(false);
    setPage(1);
  }
  function refresh() {
    setRefreshing(true);
    setReloadKey((k) => k + 1);
  }

  function viewTopic(topic: api.TopicListItem) {
    setSelectedTopic(topic);
    openDetail();
  }

  function toggleSelected(id: number) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function sendToContentAgent(topicIds: number[]) {
    setGenerateTopicIds(topicIds);
    openGenerate();
  }

  function handleGenerated(_results: api.GenerateContentResultItem[]) {
    setSelectedIds(new Set());
  }

  const allOnPage = items.length > 0 && items.every((t) => selectedIds.has(t.id));
  const someOnPage = items.some((t) => selectedIds.has(t.id));

  function toggleAllOnPage(checked: boolean) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      items.forEach((t) => (checked ? next.add(t.id) : next.delete(t.id)));
      return next;
    });
  }

  const customLabel =
    customRange[0] && customRange[1]
      ? customRange[0] === customRange[1]
        ? formatDate(customRange[0])
        : `${formatDate(customRange[0])} – ${formatDate(customRange[1])}`
      : "Custom";

  // "IT · created in the last 7 days · newest first"
  const sourceLabel = sourceType === ALL_SOURCES ? null : `${sourceTypeInfo(sourceType).label} sources`;
  const originLabel = origin === "agent" ? "by the Research Agent" : origin === "manual" ? "added manually" : null;
  const createdPhrase =
    created === "custom"
      ? customRange[0] && customRange[1]
        ? `created ${customLabel}`
        : null
      : CREATED_PHRASE[created];
  const summaryParts = [
    industry,
    sourceLabel,
    originLabel,
    debouncedSearch ? `matching “${debouncedSearch}”` : null,
    createdPhrase,
    "newest first",
  ].filter(Boolean) as string[];

  const showSkeleton = loading && data === null;

  let body;
  if (showSkeleton) {
    body = (
      <Table className="ui-topics-table" aria-busy="true" aria-label="Topics (loading)">
        <TopicsHead disabled />
        <Table.Tbody>
          {Array.from({ length: PAGE_SIZE }).map((_, i) => (
            <Table.Tr key={i} aria-hidden="true">
              <Table.Td />
              <Table.Td>
                <div className="ui-topic-cell">
                  <span className="ui-sk ui-sk-text">AI agents move from pilots to production</span>
                  <span className="ui-sk ui-sk-text">Finance leaders are putting agents on reconciliations.</span>
                </div>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Report</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">92 ————</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Run 128</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Research Agent</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">4 Dec 2026</span>
              </Table.Td>
              <Table.Td className="ui-cell-actions">
                <span className="ui-sk ui-sk-text">Actions</span>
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
              onClick={refresh}
            >
              Retry
            </Button>
          }
        >
          Couldn't load topics. {loadError}
        </Notice>
      </div>
    );
  } else if (items.length === 0) {
    body = hasActiveFilters ? (
      <EmptyPanel
        icon={IconFilterOff}
        title="No topics match these filters."
        description="Try different filters, or clear them to see every topic again."
        action={
          <Button variant="default" onClick={resetFilters}>
            Clear filters
          </Button>
        }
      />
    ) : (
      <EmptyPanel
        icon={IconMoodEmpty}
        title="No topics yet."
        description="Run the Research Agent, or add your own topic there."
        action={
          <Button
            component={Link}
            to="/"
            variant="default"
            rightSection={<IconArrowRight size={16} stroke={1.75} aria-hidden="true" />}
          >
            Go to Research Agent
          </Button>
        }
      />
    );
  } else {
    body = (
      <Table className="ui-topics-table" highlightOnHover aria-label="Topics" data-loading={loading || undefined}>
        <TopicsHead allOnPage={allOnPage} someOnPage={someOnPage} onToggleAll={toggleAllOnPage} />
        <Table.Tbody>
          {items.map((t) => {
            const source = sourceTypeInfo(t.source_type);
            const SourceIcon = source.icon;
            const selected = selectedIds.has(t.id);
            return (
              <Table.Tr key={t.id} data-selected={selected || undefined}>
                <Table.Td>
                  <Checkbox
                    checked={selected}
                    onChange={() => toggleSelected(t.id)}
                    aria-label={`Select ${t.topic_name}`}
                  />
                </Table.Td>
                <Table.Td>
                  <Tooltip label={t.caption} multiline w={340} openDelay={400} withinPortal>
                    <div className="ui-topic-cell">
                      <button type="button" className="ui-topic-title" onClick={() => viewTopic(t)}>
                        {t.topic_name}
                      </button>
                      <p className="ui-topic-caption">{t.caption}</p>
                    </div>
                  </Tooltip>
                </Table.Td>
                <Table.Td>
                  <Chip icon={<SourceIcon size={14} stroke={1.75} aria-hidden="true" />}>{source.label}</Chip>
                </Table.Td>
                <Table.Td>
                  <ScoreMeter score={t.score} />
                </Table.Td>
                <Table.Td>
                  {t.research_run_id ? (
                    <Chip>Run #{t.research_run_id}</Chip>
                  ) : (
                    <Chip tone="rank" icon={<IconUser size={14} stroke={1.75} aria-hidden="true" />}>
                      Manual
                    </Chip>
                  )}
                </Table.Td>
                <Table.Td>
                  <OriginCell topic={t} />
                </Table.Td>
                <Table.Td>
                  <div className="ui-created" title={`${formatDate(t.created_at ?? t.ist_date)}, ${formatTime(t.created_at)}`}>
                    <span>{formatDate(t.created_at ?? t.ist_date)}</span>
                    {t.created_at && <span className="ui-created-time">{formatTime(t.created_at)}</span>}
                  </div>
                </Table.Td>
                <Table.Td className="ui-cell-actions">
                  <div className="ui-row-actions">
                    <IconButton label="View details" onClick={() => viewTopic(t)}>
                      <IconEye size={20} stroke={1.75} aria-hidden="true" />
                    </IconButton>
                    <IconButton
                      label={t.source_link ? "Open source" : "No source link"}
                      disabled={!t.source_link}
                      onClick={() => window.open(t.source_link, "_blank", "noopener,noreferrer")}
                    >
                      <IconExternalLink size={20} stroke={1.75} aria-hidden="true" />
                    </IconButton>
                  </div>
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    );
  }

  const sourceData = [
    { value: ALL_SOURCES, label: "All sources" },
    ...sourceTypeOptions.map((v) => ({ value: v, label: sourceTypeInfo(v).label })),
  ];

  const filters = (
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
        label="Source"
        data={sourceData}
        value={sourceType}
        onChange={(v) => changeSource(v ?? ALL_SOURCES)}
        w={190}
        allowDeselect={false}
        leftSection={<IconWorld size={18} stroke={1.75} aria-hidden="true" />}
        rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
      />
      <div className="ui-topics-field">
        <span className="ui-field-label" id="topics-origin-label">
          Origin
        </span>
        <SegmentedControl
          aria-labelledby="topics-origin-label"
          value={origin}
          onChange={(v) => changeOrigin(v as OriginFilter)}
          data={[
            { value: "all", label: "All" },
            { value: "agent", label: "Research Agent" },
            { value: "manual", label: "Manual" },
          ]}
        />
      </div>
      <div className="ui-topics-field">
        <span className="ui-field-label">Created</span>
        <Popover opened={customOpen} onChange={closeCustom} position="bottom-end" withinPortal trapFocus>
          <Popover.Target>
            <div>
              <ChoiceBar
                label="Created"
                value={created}
                onChange={changeCreated}
                options={[
                  { value: "any", label: "Any time" },
                  { value: "today", label: "Today" },
                  { value: "7d", label: "7 days" },
                  { value: "30d", label: "30 days" },
                  {
                    value: "custom",
                    label: customLabel,
                    icon: <IconCalendar size={16} stroke={1.75} aria-hidden="true" />,
                    ariaLabel: created === "custom" ? `Custom range: ${customLabel}` : "Custom date range",
                  },
                ]}
              />
            </div>
          </Popover.Target>
          <Popover.Dropdown className="ui-range-popover">
            <DatePicker
              type="range"
              allowSingleDateInRange
              value={customRange}
              onChange={changeCustomRange}
              maxDate={todayIST()}
            />
          </Popover.Dropdown>
        </Popover>
      </div>
    </div>
  );

  return (
    <>
      <PageHeader
        icon={IconListDetails}
        eyebrow="Create"
        title="Topics"
        description="Every topic the Research Agent generated, plus the ones you added. Select topics to send them to the Content Agent."
        refresh={{ label: "Refresh topics", onClick: refresh, loading: refreshing }}
      />
      <PageBody>
        <TableCard
          title="All topics"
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
              placeholder="Search topic name or caption"
              shortcut="/"
            />
          }
          band={filters}
          footer={
            total > 0 ? (
              <>
                <span className="ui-topics-footer-range" aria-live="polite">
                  Showing {rangeFrom}–{rangeTo} of {total} {total === 1 ? "topic" : "topics"}
                </span>
                {totalPages > 1 && (
                  <Pagination total={totalPages} value={page} onChange={setPage} aria-label="Topics pages" />
                )}
              </>
            ) : undefined
          }
        >
          {body}
        </TableCard>

        <SelectionBar count={selectedIds.size} noun="topic" onClear={() => setSelectedIds(new Set())}>
          <Button
            leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />}
            onClick={() => sendToContentAgent(Array.from(selectedIds))}
          >
            Send to Content Agent
          </Button>
        </SelectionBar>
      </PageBody>

      <TopicDialog
        topic={selectedTopic}
        opened={detailOpened}
        onClose={closeDetail}
        onSend={(id) => {
          closeDetail();
          sendToContentAgent([id]);
        }}
      />

      <GenerateContentModal
        topicIds={generateTopicIds}
        opened={generateOpened}
        onClose={closeGenerate}
        onGenerated={handleGenerated}
      />
    </>
  );
}

function TopicsHead({
  allOnPage = false,
  someOnPage = false,
  onToggleAll,
  disabled,
}: {
  allOnPage?: boolean;
  someOnPage?: boolean;
  onToggleAll?: (checked: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th>
          <Checkbox
            checked={allOnPage}
            indeterminate={someOnPage && !allOnPage}
            disabled={disabled}
            onChange={(e) => onToggleAll?.(e.currentTarget.checked)}
            aria-label="Select all on this page"
          />
        </Table.Th>
        <Table.Th>Topic</Table.Th>
        <Table.Th>Source</Table.Th>
        <Table.Th>Score</Table.Th>
        <Table.Th>Run</Table.Th>
        <Table.Th>Origin</Table.Th>
        <Table.Th>Created</Table.Th>
        <Table.Th className="ui-cell-actions">Actions</Table.Th>
      </Table.Tr>
    </Table.Thead>
  );
}

// Who the topic came from: the Research Agent, or the person who added it.
function OriginCell({ topic }: { topic: api.TopicListItem }) {
  if (topic.is_own_topic) {
    return (
      <span className="ui-origin">
        <Avatar name={topic.author_name} size="sm" />
        {topic.author_name ?? "Unknown author"}
      </span>
    );
  }
  return (
    <span className="ui-origin">
      <span className="ui-origin-tile" aria-hidden="true">
        <IconSparkles size={14} stroke={1.75} />
      </span>
      Research Agent
    </span>
  );
}

// Where the topic came from, loaded when the dialog opens: all the articles a researched topic was built from (main one
// first) with its citations (which line is taken from where), or the one link of a user-typed topic (or of a topic
// made by the earlier, removed Research Agent version).
type LoadedSources = { id: number; data: api.TopicSources | null };

function useTopicSources(topicId: number | null): LoadedSources | null {
  const [loaded, setLoaded] = useState<LoadedSources | null>(null);

  useEffect(() => {
    if (topicId === null) return;
    let cancelled = false;
    api
      .getTopicSources(topicId)
      .then((res) => !cancelled && setLoaded({ id: topicId, data: res }))
      .catch(() => !cancelled && setLoaded({ id: topicId, data: null }));
    return () => {
      cancelled = true;
    };
  }, [topicId]);

  return loaded && loaded.id === topicId ? loaded : null;
}

function TopicSourcesBlock({ current, isOwnTopic }: { current: LoadedSources | null; isOwnTopic: boolean }) {
  const sources = current?.data?.sources ?? [];
  const hasCitations = (current?.data?.citations ?? []).length > 0;
  const title =
    current && current.data && sources.length > 0
      ? `Based on ${sources.length} ${sources.length === 1 ? "source" : "sources"}`
      : "Sources";

  return (
    <section className="ui-topic-block" aria-busy={current === null || undefined}>
      <h3 className="ui-topic-block-title">{title}</h3>
      {current === null ? (
        <p className="ui-topic-block-text">
          <span className="ui-sk ui-sk-text">Loading the sources of this topic</span>
        </p>
      ) : current.data === null ? (
        <p className="ui-topic-block-text">Couldn't load the sources. Close and open the topic again to retry.</p>
      ) : sources.length === 0 ? (
        <p className="ui-topic-block-text">This topic has no source link.</p>
      ) : (
        <>
          <ul className="ui-topic-sources">
            {sources.map((s, i) => (
              <li key={s.url} className="ui-topic-source">
                <span className="ui-topic-source-name">
                  <SourceNumber n={i + 1} />
                  {s.source}
                  {s.is_primary && sources.length > 1 && <Chip>Main</Chip>}
                </span>
                <a className="ui-topic-source-link" href={s.url} target="_blank" rel="noreferrer">
                  {s.title}
                  <IconExternalLink size={14} stroke={1.75} aria-hidden="true" />
                </a>
                {s.published && <span className="ui-topic-source-date">{formatDate(s.published)}</span>}
              </li>
            ))}
          </ul>
          <p className="ui-topic-cite-note">
            {hasCitations ? (
              <>
                The number after each sentence of the caption and short brief is the source it is taken from; hover
                over it to see the exact words. <IconPencil size={12} stroke={2} aria-hidden="true" /> marks the
                agent&apos;s own wording.
              </>
            ) : isOwnTopic ? (
              "Added by hand, so its sentences are not linked to sources."
            ) : (
              "This topic was made before line-by-line sources were recorded."
            )}
          </p>
        </>
      )}
    </section>
  );
}

function TopicDialog({
  topic,
  opened,
  onClose,
  onSend,
}: {
  topic: api.TopicListItem | null;
  opened: boolean;
  onClose: () => void;
  onSend: (id: number) => void;
}) {
  // The page keeps the last viewed topic, so the content stays while the dialog animates out.
  const t = topic;
  const loaded = useTopicSources(t?.id ?? null);
  const citations = loaded?.data?.citations;
  const sources = loaded?.data?.sources;

  return (
    <Modal opened={opened} onClose={onClose} title={t?.topic_name ?? "Topic"} size={560} centered closeButtonProps={{ "aria-label": "Close topic details" }}>
      {t && (
        <>
          <p className="ui-topic-dialog-lede">
            Topic #{t.id} · {sourceTypeInfo(t.source_type).label} ·{" "}
            {t.research_run_id ? `Run #${t.research_run_id}` : "Manual"} · {formatDate(t.created_at ?? t.ist_date)}
          </p>

          <div className="ui-topic-dialog-summary">
            <ScoreMeter score={t.score} />
            <div className="ui-topic-dialog-summary-text">
              <span className="ui-topic-dialog-summary-label">Relevance score</span>
              <span className="ui-topic-dialog-origin">
                {t.is_own_topic ? <IconUser size={14} stroke={1.75} aria-hidden="true" /> : <IconSparkles size={14} stroke={1.75} aria-hidden="true" />}
                {t.is_own_topic ? `Submitted by ${t.author_name ?? "an unknown author"}` : "Generated by the Research Agent"}
              </span>
            </div>
          </div>

          <section className="ui-topic-block">
            <h3 className="ui-topic-block-title">Caption</h3>
            <p className="ui-topic-block-text">
              <CitedText text={t.caption} part="caption" citations={citations} sources={sources} />
            </p>
          </section>
          {t.short_brief && (
            <section className="ui-topic-block">
              <h3 className="ui-topic-block-title">Short brief</h3>
              <p className="ui-topic-block-text">
                <CitedText text={t.short_brief} part="brief" citations={citations} sources={sources} />
              </p>
            </section>
          )}
          <TopicSourcesBlock current={loaded} isOwnTopic={t.is_own_topic} />

          <div className="ui-dialog-footer">
            <Button variant="default" onClick={onClose}>
              Close
            </Button>
            {t.source_link && (
              <Button
                component="a"
                href={t.source_link}
                target="_blank"
                rel="noreferrer"
                variant="default"
                leftSection={<IconExternalLink size={18} stroke={1.75} aria-hidden="true" />}
              >
                Open source
              </Button>
            )}
            <Button leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />} onClick={() => onSend(t.id)}>
              Send to Content Agent
            </Button>
          </div>
        </>
      )}
    </Modal>
  );
}
