import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Popover, SegmentedControl, Select, Table } from "@mantine/core";
import { DatePicker } from "@mantine/dates";
import { IconCalendar, IconFilterOff, IconHistory, IconRefresh, IconSelector, IconUser } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { formatDate, formatDateTime, formatRelative } from "../lib/format";
import { dayRange, todayIST, type DateRange, type DayRangeChoice } from "../lib/dateRange";
import { useKeptList } from "../lib/useKeptList";
import { Avatar } from "../components/ui/Avatar";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { ExternalLink } from "../components/ui/ExternalLink";
import { Notice } from "../components/ui/Notice";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { PaginationBar } from "../components/ui/PaginationBar";
import { StatusChip } from "../components/ui/StatusChip";
import { TableCard } from "../components/ui/TableCard";

const PAGE_SIZE = 50; // the server's page size
const EVERYONE = "all";

const KIND_PHRASE: Record<api.ActivityKind, string | null> = {
  all: null,
  sign_ins: "sign-ins",
  posting: "posting",
  notes: "notebook changes",
  assistant: "done by the Assistant",
};
const WHEN_PHRASE: Record<Exclude<DayRangeChoice, "custom">, string | null> = {
  any: null,
  today: "today",
  "7d": "last 7 days",
  "30d": "last 30 days",
};

// Who signed in (and who failed to), and who posted, scheduled, removed or deleted what and when: the audit log as
// plain lines, newest first. Admin only; the server pages it, 50 rows at a time.
export default function ActivityLog() {
  const { token } = useAuth();
  const [kind, setKind] = useState<api.ActivityKind>("all");
  const [person, setPerson] = useState(EVERYONE);
  const [when, setWhen] = useState<DayRangeChoice>("7d");
  const [customRange, setCustomRange] = useState<DateRange>([null, null]);
  const [customOpen, setCustomOpen] = useState(false);
  const beforeCustom = useRef<DayRangeChoice>("7d");
  const [page, setPage] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);
  const [people, setPeople] = useState(() => api.peekUsers()?.data ?? []);

  const [dateFrom, dateTo] = dayRange(when, customRange);
  const asked = useMemo<api.ActivityFilters>(
    () => ({ kind, userId: person === EVERYONE ? null : Number(person), dateFrom, dateTo, page }),
    [kind, person, dateFrom, dateTo, page],
  );
  // The browser's copy of these filters shows at once; the effect below always asks the server.
  const [data, setData] = useKeptList(asked, api.peekActivity);
  const [loadedAt, setLoadedAt] = useState(() => Date.now()); // "22m ago" counts from when the rows arrived
  // Which query the current `data` / error answer; `loading` is derived from it.
  const [answered, setAnswered] = useState<{ key: string; error: string | null } | null>(null);
  const queryKey = [kind, person, dateFrom, dateTo, page, reloadKey].join("|");
  const loading = answered?.key !== queryKey;
  const loadError = answered?.error ?? null;

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    api
      .listActivity(token, asked)
      .then(
        (result) => {
          if (cancelled) return;
          setData(result);
          setLoadedAt(Date.now());
          setAnswered({ key: queryKey, error: null });
        },
        (err) => {
          if (cancelled) return;
          setAnswered({ key: queryKey, error: err instanceof ApiError ? err.message : "Please try again." });
        },
      );
    return () => {
      cancelled = true;
    };
  }, [token, queryKey, asked, setData]);

  useEffect(() => {
    if (!token) return;
    api.listUsers(token).then(setPeople, () => undefined); // the filter then has only the people it knows
  }, [token]);

  function changeWhen(v: DayRangeChoice) {
    if (v === "custom") {
      if (when !== "custom") beforeCustom.current = when;
      setCustomOpen(true);
    } else {
      setCustomOpen(false);
    }
    setWhen(v);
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
    if (!open && when === "custom" && !(customRange[0] && customRange[1])) setWhen(beforeCustom.current);
  }
  function resetFilters() {
    setKind("all");
    setPerson(EVERYONE);
    setWhen("any");
    setCustomRange([null, null]);
    setPage(1);
  }
  const refresh = () => setReloadKey((k) => k + 1);

  const customLabel =
    customRange[0] && customRange[1]
      ? customRange[0] === customRange[1]
        ? formatDate(customRange[0])
        : `${formatDate(customRange[0])} – ${formatDate(customRange[1])}`
      : "Custom";
  const personName = people.find((u) => String(u.id) === person)?.name ?? null;
  const whenPhrase = when === "custom" ? (customRange[0] && customRange[1] ? customLabel : null) : WHEN_PHRASE[when];
  const summary = [KIND_PHRASE[kind] ?? "everything", personName, whenPhrase, "newest first"].filter(Boolean).join(" · ");
  const filtered = kind !== "all" || person !== EVERYONE || when !== "any";
  const showSkeleton = loading && data === null && loadError === null;
  const items = data?.items ?? [];

  let body;
  if (showSkeleton) {
    body = (
      <Table className="ui-activity-table" aria-busy="true" aria-label="Activity (loading)">
        <ActivityHead />
        <Table.Tbody>
          {[0, 1, 2, 3, 4].map((i) => (
            <Table.Tr key={i} aria-hidden="true">
              <Table.Td>
                <span className="ui-sk ui-sk-text">22m ago</span>
              </Table.Td>
              <Table.Td>
                <div className="ui-person">
                  <span className="ui-avatar ui-sk" />
                  <span className="ui-person-text">
                    <span className="ui-person-name ui-sk ui-sk-text">Firstname Lastname</span>
                    <span className="ui-person-detail ui-sk ui-sk-text">firstname@dynatech.com</span>
                  </span>
                </div>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Published on LinkedIn</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Copilot in Dynamics 365</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">From 10.0.0.1</span>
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
            <Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />} onClick={refresh}>
              Retry
            </Button>
          }
        >
          Couldn't load the activity log. {loadError}
        </Notice>
      </div>
    );
  } else if (items.length === 0) {
    body = filtered ? (
      <EmptyPanel
        compact
        icon={IconFilterOff}
        title="Nothing recorded for these filters."
        description="Try another person or a longer time."
        action={
          <Button variant="default" onClick={resetFilters}>
            Show everything
          </Button>
        }
      />
    ) : (
      <EmptyPanel
        compact
        icon={IconHistory}
        title="Nothing recorded yet."
        description="Sign-ins, posting and notebook changes show up here as they happen."
      />
    );
  } else {
    body = (
      <Table className="ui-activity-table" aria-busy={loading || undefined}>
        <ActivityHead />
        <Table.Tbody>
          {items.map((row) => (
            <Table.Tr key={row.id}>
              <Table.Td className="ui-activity-when" title={formatDateTime(row.at)}>
                {formatRelative(row.at, loadedAt)}
              </Table.Td>
              <Table.Td>
                {row.user ? (
                  <div className="ui-person">
                    <Avatar name={row.user.name} size="sm" />
                    <span className="ui-person-text">
                      <span className="ui-person-name">{row.user.name}</span>
                      <span className="ui-person-detail" title={row.user.email}>
                        {row.user.email}
                      </span>
                    </span>
                  </div>
                ) : (
                  <span className="ui-cell-muted">{row.kind === "sign_in" ? "No account" : "The app"}</span>
                )}
              </Table.Td>
              <Table.Td>
                <div className="ui-activity-what">
                  {row.tone && (
                    <StatusChip tone={row.tone} label={row.tone === "danger" ? "Failed" : "Check"} />
                  )}
                  <span>{row.summary}</span>
                </div>
              </Table.Td>
              <Table.Td>
                <div className="ui-activity-item">
                  {row.item &&
                    (row.item.link ? (
                      <Link to={row.item.link} className="ui-link ui-activity-item-title" data-size="sm">
                        {row.item.title}
                      </Link>
                    ) : (
                      <span className="ui-activity-item-title">{row.item.title}</span>
                    ))}
                  {row.post_url && (
                    <ExternalLink href={row.post_url} size="sm">
                      View on LinkedIn
                    </ExternalLink>
                  )}
                  {!row.item && !row.post_url && <span className="ui-cell-muted">—</span>}
                </div>
              </Table.Td>
              <Table.Td>
                {row.extra.length > 0 ? (
                  <ul className="ui-activity-extra">
                    {row.extra.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                ) : (
                  <span className="ui-cell-muted">—</span>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  }

  const filters = (
    <div className="ui-filter-band">
      <div className="ui-filter-field">
        <span className="ui-field-label" id="activity-kind-label">
          Show
        </span>
        <SegmentedControl
          aria-labelledby="activity-kind-label"
          value={kind}
          onChange={(v) => {
            setKind(v as api.ActivityKind);
            setPage(1);
          }}
          data={[
            { value: "all", label: "Everything" },
            { value: "sign_ins", label: "Sign-ins" },
            { value: "posting", label: "Posting" },
            { value: "notes", label: "Notebook" },
            { value: "assistant", label: "Assistant" },
          ]}
        />
      </div>
      <Select
        label="Person"
        data={[{ value: EVERYONE, label: "Everyone" }, ...people.map((u) => ({ value: String(u.id), label: u.name }))]}
        value={person}
        onChange={(v) => {
          setPerson(v ?? EVERYONE);
          setPage(1);
        }}
        w={220}
        searchable
        allowDeselect={false}
        leftSection={<IconUser size={18} stroke={1.75} aria-hidden="true" />}
        rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
      />
      <div className="ui-filter-field">
        <span className="ui-field-label">When</span>
        <Popover opened={customOpen} onChange={closeCustom} position="bottom-end" withinPortal trapFocus>
          <Popover.Target>
            <div>
              <ChoiceBar
                label="When"
                value={when}
                onChange={changeWhen}
                options={[
                  { value: "any", label: "Any time" },
                  { value: "today", label: "Today" },
                  { value: "7d", label: "7 days" },
                  { value: "30d", label: "30 days" },
                  {
                    value: "custom",
                    label: customLabel,
                    icon: <IconCalendar size={16} stroke={1.75} aria-hidden="true" />,
                    ariaLabel: when === "custom" ? `Custom range: ${customLabel}` : "Custom date range",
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
        icon={IconHistory}
        eyebrow="Admin"
        title="Activity log"
        description="Who signed in, who posted, scheduled, removed or deleted what and when, changes to the Assistant's notebook, and what the Assistant did for people. A failed sign-in shows the email typed and where it came from, never the password."
        refresh={{ label: "Refresh the activity log", onClick: refresh, loading: loading && !showSkeleton }}
      />
      <PageBody>
        <TableCard
          title="Activity"
          count={data === null ? undefined : data.total}
          busy={loading}
          summary={summary.charAt(0).toUpperCase() + summary.slice(1)}
          band={filters}
          footer={
            data && data.total > 0 ? (
              <PaginationBar page={page} pageSize={PAGE_SIZE} total={data.total} noun="event" onChange={setPage} inFooter />
            ) : undefined
          }
        >
          {loadError && data !== null && (
            <div className="ui-table-card-pad">
              <Notice
                tone="error"
                action={
                  <Button variant="default" onClick={refresh} loading={loading}>
                    Retry
                  </Button>
                }
              >
                Couldn't load the newest activity, so this may be out of date. {loadError}
              </Notice>
            </div>
          )}
          {body}
        </TableCard>
      </PageBody>
    </>
  );
}

function ActivityHead() {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th className="ui-activity-when">When</Table.Th>
        <Table.Th className="ui-activity-col-who">Who</Table.Th>
        <Table.Th className="ui-activity-col-what">What happened</Table.Th>
        <Table.Th className="ui-activity-col-item">Item</Table.Th>
        <Table.Th className="ui-activity-col-details">Details</Table.Th>
      </Table.Tr>
    </Table.Thead>
  );
}
