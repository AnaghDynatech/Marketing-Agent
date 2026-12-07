import { useEffect, useMemo, useState } from "react";
import { Button, Modal, Select, Table } from "@mantine/core";
import {
  IconArticle,
  IconBook,
  IconBrandYoutube,
  IconDatabase,
  IconFile,
  IconFileSpreadsheet,
  IconFileText,
  IconFileTypePdf,
  IconFilterOff,
  IconPlus,
  IconRefresh,
  IconSelector,
  IconUpload,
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
import { SearchField } from "../components/ui/SearchField";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { FileDropzone } from "../components/ui/FileDropzone";
import { PaginationBar } from "../components/ui/PaginationBar";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { Chip } from "../components/ui/Chip";

const INDUSTRIES = ["IT"];
const PAGE_SIZE = 10;
const ALL = "all";
const ACCEPT = ".xlsx,.csv,.docx,.pdf,.txt";

const TYPE_INFO: Record<string, { label: string; plural: string; icon: Icon }> = {
  blog: { label: "Blog", plural: "Blogs", icon: IconArticle },
  ebook: { label: "eBook", plural: "eBooks", icon: IconBook },
  video: { label: "YouTube", plural: "YouTube", icon: IconBrandYoutube },
};
const typeInfo = (value: string) => TYPE_INFO[value] ?? { label: value, plural: value, icon: IconWorld };

type LoadResult = { sources: api.Source[] | null; error: string | null };

async function fetchSources(industry: string): Promise<LoadResult> {
  try {
    return { sources: await api.listSources(industry), error: null };
  } catch (err) {
    return { sources: null, error: err instanceof ApiError ? err.message : "Failed to load sources." };
  }
}

// "https://www.linkedin.com/showcase/x/posts/?feed=1" -> host "linkedin.com", path "/showcase/x/posts/?feed=1"
function splitUrl(url: string): { host: string; path: string } {
  try {
    const u = new URL(url);
    const path = `${u.pathname === "/" ? "" : decodeURIComponent(u.pathname)}${u.search}`;
    return { host: u.host.replace(/^www\./, ""), path };
  } catch {
    return { host: url, path: "" };
  }
}

function fileIcon(filename: string) {
  const ext = filename.split(".").pop()?.toLowerCase();
  if (ext === "xlsx" || ext === "csv") return <IconFileSpreadsheet size={26} stroke={1.75} aria-hidden="true" />;
  if (ext === "pdf") return <IconFileTypePdf size={26} stroke={1.75} aria-hidden="true" />;
  if (ext === "docx" || ext === "txt") return <IconFileText size={26} stroke={1.75} aria-hidden="true" />;
  return <IconFile size={26} stroke={1.75} aria-hidden="true" />;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function Sources() {
  const { token } = useAuth();
  const [industry, setIndustry] = useState(INDUSTRIES[0]);
  const [sources, setSources] = useState<api.Source[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState(ALL);
  const [categoryFilter, setCategoryFilter] = useState(ALL);
  const [page, setPage] = useState(1);

  const [dialogOpen, setDialogOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);

  function applyLoaded(result: LoadResult) {
    if (result.error) {
      notify.error({ title: "Could not load sources", message: result.error });
      setLoadError(result.error);
    } else {
      setSources(result.sources);
      setLoadError(null);
    }
    setLoading(false);
  }

  useEffect(() => {
    let cancelled = false;
    fetchSources(industry).then((result) => {
      if (!cancelled) applyLoaded(result);
    });
    return () => {
      cancelled = true;
    };
  }, [industry]);

  function reload() {
    setLoading(true);
    fetchSources(industry).then(applyLoaded);
  }

  const all = useMemo(() => sources ?? [], [sources]);
  const categories = useMemo(
    () => Array.from(new Set(all.map((s) => s.category))).sort((a, b) => a.localeCompare(b)),
    [all],
  );
  const typeCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of all) counts.set(s.source_type, (counts.get(s.source_type) ?? 0) + 1);
    return counts;
  }, [all]);

  const q = query.trim().toLowerCase();
  const visible = all.filter(
    (s) =>
      (typeFilter === ALL || s.source_type === typeFilter) &&
      (categoryFilter === ALL || s.category === categoryFilter) &&
      (!q || `${s.category} ${s.url}`.toLowerCase().includes(q)),
  );
  const hasFilters = typeFilter !== ALL || categoryFilter !== ALL || q !== "";
  const lastPage = Math.max(1, Math.ceil(visible.length / PAGE_SIZE));
  const currentPage = Math.min(page, lastPage);
  const pageRows = visible.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);

  function resetFilters() {
    setQuery("");
    setTypeFilter(ALL);
    setCategoryFilter(ALL);
    setPage(1);
  }

  function resetDialog() {
    setDialogOpen(false);
    setFile(null);
  }

  async function handleImport() {
    if (!token || !file) {
      notify.warning({ title: "No file selected", message: "Choose a file that lists the links." });
      return;
    }
    setImporting(true);
    try {
      const result = await api.uploadSource(token, industry, file);
      if (result.added > 0) {
        notify.success({
          title: `Added ${result.added} ${result.added === 1 ? "source" : "sources"}`,
          message: result.skipped
            ? `${result.skipped} ${result.skipped === 1 ? "link was" : "links were"} already in the list.`
            : `Filed under ${result.categories.length} ${result.categories.length === 1 ? "category" : "categories"}: ${result.categories.slice(0, 3).join(", ")}${result.categories.length > 3 ? ` and ${result.categories.length - 3} more` : ""}.`,
        });
      } else {
        notify.info({
          title: "Nothing new to add",
          message: `${result.found === 1 ? "That link is" : `All ${result.found} links are`} already in the list.`,
        });
      }
      if (result.warnings.length > 0) {
        notify.warning({
          title: `${result.warnings.length} ${result.warnings.length === 1 ? "item was" : "items were"} skipped`,
          message: result.warnings[0],
        });
      }
      resetDialog();
      resetFilters();
      reload();
    } catch (err) {
      notify.error({
        title: "Couldn't add these links",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setImporting(false);
    }
  }

  const showSkeleton = loading && sources === null;

  let body;
  if (showSkeleton) {
    body = (
      <Table className="ui-sources-table" aria-busy="true" aria-label="Sources (loading)">
        <SourcesHead />
        <Table.Tbody>
          {Array.from({ length: PAGE_SIZE }).map((_, i) => (
            <Table.Tr key={i} aria-hidden="true">
              <Table.Td>
                <span className="ui-sk ui-sk-text">YouTube</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">Microsoft Dynamics 365</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">www.microsoft.com/en-us/dynamics-365/blog</span>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-sk-text">24 Nov 2026</span>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  } else if (loadError && sources === null) {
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
          Couldn't load sources. {loadError}
        </Notice>
      </div>
    );
  } else if (all.length === 0) {
    body = (
      <EmptyPanel
        icon={IconDatabase}
        title="No sources yet."
        description="Add a file that lists the websites and videos the Research Agent should read."
        action={
          <Button
            variant="default"
            leftSection={<IconPlus size={18} stroke={1.75} aria-hidden="true" />}
            onClick={() => setDialogOpen(true)}
          >
            Add source
          </Button>
        }
      />
    );
  } else if (visible.length === 0) {
    body = (
      <EmptyPanel
        icon={IconFilterOff}
        title="No sources match."
        description="Try another word, type or category."
        action={
          <Button variant="default" onClick={resetFilters}>
            Show all sources
          </Button>
        }
      />
    );
  } else {
    body = (
      <Table className="ui-sources-table" highlightOnHover aria-label="Sources">
        <SourcesHead />
        <Table.Tbody>
          {pageRows.map((s) => {
            const info = typeInfo(s.source_type);
            const TypeIcon = info.icon;
            const { host, path } = splitUrl(s.url);
            return (
              <Table.Tr key={s.id}>
                <Table.Td>
                  <Chip icon={<TypeIcon size={14} stroke={1.75} aria-hidden="true" />}>{info.label}</Chip>
                </Table.Td>
                <Table.Td className="ui-sources-category">{s.category}</Table.Td>
                <Table.Td>
                  <a className="ui-source-link" href={s.url} target="_blank" rel="noreferrer" title={s.url}>
                    <span className="ui-source-tile" aria-hidden="true">
                      <IconWorld size={18} stroke={1.75} />
                    </span>
                    <span className="ui-source-text">
                      <span className="ui-source-host">{host}</span>
                      {path && <span className="ui-source-path">{path}</span>}
                    </span>
                    <span className="sr-only"> (opens in a new tab)</span>
                  </a>
                </Table.Td>
                <Table.Td className="ui-cell-muted" title={formatDateTime(s.created_at)}>
                  {formatDate(s.created_at)}
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    );
  }

  const typeOptions = [
    { value: ALL, label: "All", count: all.length, icon: null as Icon | null },
    ...Array.from(typeCounts.entries()).map(([value, count]) => ({
      value,
      label: typeInfo(value).plural,
      count,
      icon: typeInfo(value).icon as Icon | null,
    })),
  ];

  const summary = showSkeleton
    ? "Loading sources…"
    : hasFilters
      ? `${visible.length} of ${all.length} sources match · newest first`
      : [
          ...Array.from(typeCounts.entries()).map(
            ([value, count]) => `${count} ${count === 1 ? typeInfo(value).label : typeInfo(value).plural}`,
          ),
          "newest first",
        ].join(" · ");

  return (
    <>
      <PageHeader
        icon={IconDatabase}
        eyebrow="Library"
        title="Sources"
        description="Websites and videos the Research Agent reads first, before it searches the wider web."
        actions={
          <Button
            leftSection={<IconPlus size={18} stroke={1.75} aria-hidden="true" />}
            onClick={() => setDialogOpen(true)}
          >
            Add source
          </Button>
        }
      />
      <PageBody>
        <TableCard
          title={`Sources for ${industry}`}
          count={showSkeleton ? undefined : all.length}
          busy={loading}
          summary={summary}
          actions={
            <>
              <Select
                aria-label="Industry"
                data={INDUSTRIES}
                value={industry}
                onChange={(v) => {
                  if (!v || v === industry) return;
                  setIndustry(v);
                  setSources(null);
                  setLoading(true);
                  resetFilters();
                }}
                w={150}
                allowDeselect={false}
                leftSection={<span className="ui-select-prefix">Industry</span>}
                leftSectionWidth={84}
                leftSectionPointerEvents="none"
                rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
              />
              <SearchField
                value={query}
                onChange={(v) => {
                  setQuery(v);
                  setPage(1);
                }}
                placeholder="Search link or category"
              />
            </>
          }
          band={
            all.length > 0 ? (
              <div className="ui-sources-filters">
                <ChoiceBar
                  variant="pills"
                  showCheck={false}
                  label="Filter sources by type"
                  value={typeFilter}
                  onChange={(v) => {
                    setTypeFilter(v);
                    setPage(1);
                  }}
                  options={typeOptions.map((o) => {
                    const OptionIcon = o.icon;
                    return {
                      value: o.value,
                      ariaLabel: `${o.label}, ${o.count}`,
                      label: (
                        <>
                          <span className="ui-choice-count" aria-hidden="true">
                            {o.count}
                          </span>
                          {OptionIcon && <OptionIcon size={16} stroke={1.75} aria-hidden="true" />}
                          {o.label}
                        </>
                      ),
                    };
                  })}
                />
                <Select
                  aria-label="Category"
                  data={[{ value: ALL, label: "All categories" }, ...categories.map((c) => ({ value: c, label: c }))]}
                  value={categoryFilter}
                  onChange={(v) => {
                    setCategoryFilter(v ?? ALL);
                    setPage(1);
                  }}
                  w={290}
                  allowDeselect={false}
                  leftSection={<span className="ui-select-prefix">Category</span>}
                  leftSectionWidth={84}
                  leftSectionPointerEvents="none"
                  rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
                />
              </div>
            ) : undefined
          }
          footer={
            visible.length > 0 ? (
              <PaginationBar
                page={currentPage}
                pageSize={PAGE_SIZE}
                total={visible.length}
                noun="source"
                onChange={setPage}
                inFooter
              />
            ) : undefined
          }
        >
          {body}
        </TableCard>
      </PageBody>

      <Modal opened={dialogOpen} onClose={() => !importing && resetDialog()} title="Add a source" size={560} centered>
        <p className="ui-source-dialog-note">
          The Research Agent reads the links for {industry} topics before it searches the web. We read every link in
          the file and add each one as its own source. The file itself isn't kept.
        </p>
        <div className="ui-asset-form">
          <div className="ui-asset-field">
            <span className="ui-field-label">
              File <span className="ui-field-required">*</span>
            </span>
            <FileDropzone
              file={file}
              onChange={setFile}
              accept={ACCEPT}
              disabled={importing}
              hint="Excel, CSV, Word, PDF or text that lists the links"
              meta={file ? `${(file.name.split(".").pop() ?? "").toUpperCase()} · ${formatBytes(file.size)}` : undefined}
              preview={file ? fileIcon(file.name) : undefined}
            />
          </div>

          <p className="ui-field-hint">
            Categories come from the file: a Category column, a heading above a group of links, or the sheet name.
            Links with none go under “Uncategorized”.
          </p>

          <div className="ui-dialog-footer">
            <p className="ui-dialog-footer-note">
              Fields marked <span className="ui-field-required">*</span> are required.
            </p>
            <Button variant="default" onClick={resetDialog} disabled={importing}>
              Cancel
            </Button>
            <Button
              loading={importing}
              leftSection={<IconUpload size={18} stroke={1.75} aria-hidden="true" />}
              onClick={handleImport}
            >
              Import links
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}

function SourcesHead() {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th>Type</Table.Th>
        <Table.Th>Category</Table.Th>
        <Table.Th>Name / URL</Table.Th>
        <Table.Th>Added</Table.Th>
      </Table.Tr>
    </Table.Thead>
  );
}
