import { useEffect, useMemo, useState } from "react";
import { Autocomplete, Button, Modal, Select, Table, TextInput } from "@mantine/core";
import {
  IconArticle,
  IconBook,
  IconBrandYoutube,
  IconDatabase,
  IconDeviceFloppy,
  IconFile,
  IconFileSpreadsheet,
  IconFileText,
  IconFileTypePdf,
  IconFilterOff,
  IconLink,
  IconPencil,
  IconPlus,
  IconRefresh,
  IconSelector,
  IconTrash,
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
import { IconButton } from "../components/ui/IconButton";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { canManageSources } from "../lib/status";

const INDUSTRIES = ["IT"];
const PAGE_SIZE = 10;
const ALL = "all";
const ACCEPT = ".xlsx,.csv,.docx,.pdf,.txt";
// Type choice when adding one link: worked out from the link unless the person picks one.
const AUTO_TYPE = "auto";
const LINK_TYPE_OPTIONS = [
  { value: AUTO_TYPE, label: "Work it out from the link" },
  { value: "blog", label: "Blog" },
  { value: "ebook", label: "eBook" },
  { value: "video", label: "YouTube" },
];
type AddMode = "link" | "file";
/** What the one-link form holds, for adding a source or editing one. */
type LinkDraft = { url: string; type: string; category: string };
const EMPTY_DRAFT: LinkDraft = { url: "", type: AUTO_TYPE, category: "" };

const TYPE_INFO: Record<string, { label: string; plural: string; icon: Icon }> = {
  blog: { label: "Blog", plural: "Blogs", icon: IconArticle },
  ebook: { label: "eBook", plural: "eBooks", icon: IconBook },
  video: { label: "YouTube", plural: "YouTube", icon: IconBrandYoutube },
};
const typeInfo = (value: string) => TYPE_INFO[value] ?? { label: value, plural: value, icon: IconWorld };
/** "a Blog source", "an eBook source", "a YouTube source". */
const typeSource = (value: string) => {
  const label = typeInfo(value).label;
  return `${/^[aeiou]/i.test(label) ? "an" : "a"} ${label} source`;
};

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
  const { token, user } = useAuth();
  // Marketing Head and Admin add and delete sources; everyone else sees the list only (the server checks too).
  const canManage = canManageSources(user?.role);
  const [industry, setIndustry] = useState(INDUSTRIES[0]);
  // The browser's copy shows at once; the effect below asks the server for the newest list.
  const [sources, setSources] = useState(() => api.peekSources(INDUSTRIES[0])?.data ?? null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState(ALL);
  const [categoryFilter, setCategoryFilter] = useState(ALL);
  const [page, setPage] = useState(1);

  const [dialogOpen, setDialogOpen] = useState(false);
  const [addMode, setAddMode] = useState<AddMode>("link");
  const [draft, setDraft] = useState<LinkDraft>(EMPTY_DRAFT);
  const [linkError, setLinkError] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [saving, setSaving] = useState(false);

  const [toEdit, setToEdit] = useState<api.Source | null>(null);
  const [editDraft, setEditDraft] = useState<LinkDraft>(EMPTY_DRAFT);
  const [editError, setEditError] = useState<string | null>(null);
  const [editSaving, setEditSaving] = useState(false);

  const [toDelete, setToDelete] = useState<api.Source | null>(null);
  const [deleting, setDeleting] = useState(false);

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
    setAddMode("link");
    setDraft(EMPTY_DRAFT);
    setLinkError(null);
    setFile(null);
  }

  async function handleAddLink() {
    if (!token) return;
    if (!draft.url.trim()) {
      setLinkError("Enter the link to add.");
      return;
    }
    setSaving(true);
    try {
      const added = await api.addSource(
        token,
        industry,
        draft.url.trim(),
        draft.type === AUTO_TYPE ? null : draft.type,
        draft.category.trim(),
      );
      notify.success({
        title: "Source added",
        message: `${splitUrl(added.url).host} is in the list as ${typeSource(added.source_type)} under “${added.category}”.`,
      });
      resetDialog();
      resetFilters();
      reload();
    } catch (err) {
      // A link that can't be a source, or is already in the list: say so under the field.
      if (err instanceof ApiError && (err.status === 400 || err.status === 409)) {
        setLinkError(err.message);
      } else {
        notify.error({
          title: "Couldn't add this source",
          message: err instanceof ApiError ? err.message : "Please try again.",
        });
      }
    } finally {
      setSaving(false);
    }
  }

  function openEdit(source: api.Source) {
    setToEdit(source);
    setEditDraft({
      url: source.url,
      type: source.source_type in TYPE_INFO ? source.source_type : AUTO_TYPE,
      category: source.category,
    });
    setEditError(null);
  }

  function closeEdit() {
    setToEdit(null);
    setEditError(null);
  }

  async function handleEdit() {
    if (!token || !toEdit) return;
    if (!editDraft.url.trim()) {
      setEditError("Enter the link.");
      return;
    }
    setEditSaving(true);
    try {
      const saved = await api.updateSource(
        token,
        toEdit.id,
        editDraft.url.trim(),
        editDraft.type === AUTO_TYPE ? null : editDraft.type,
        editDraft.category.trim(),
      );
      notify.success({
        title: "Source updated",
        message: `${splitUrl(saved.url).host} is ${typeSource(saved.source_type)} under “${saved.category}”.`,
      });
      closeEdit();
      reload();
    } catch (err) {
      // A link that can't be a source, or one another source already has: say so under the field.
      if (err instanceof ApiError && (err.status === 400 || err.status === 409)) {
        setEditError(err.message);
      } else {
        notify.error({
          title: "Couldn't update this source",
          message: err instanceof ApiError ? err.message : "Please try again.",
        });
        if (err instanceof ApiError && err.status === 404) {
          closeEdit();
          reload();
        }
      }
    } finally {
      setEditSaving(false);
    }
  }

  async function handleDelete() {
    if (!token || !toDelete) return;
    setDeleting(true);
    try {
      await api.deleteSource(token, toDelete.id);
      notify.success({
        title: "Source deleted",
        message: `The agents no longer read ${splitUrl(toDelete.url).host}. Topics and posts made from it stay.`,
      });
      setToDelete(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Couldn't delete this source",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
      if (err instanceof ApiError && err.status === 404) {
        setToDelete(null);
        reload();
      }
    } finally {
      setDeleting(false);
    }
  }

  async function handleImport() {
    if (!token || !file) {
      notify.warning({ title: "No file selected", message: "Choose a file that lists the links." });
      return;
    }
    setSaving(true);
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
      setSaving(false);
    }
  }

  const showSkeleton = loading && sources === null;

  let body;
  if (showSkeleton) {
    body = (
      <Table className="ui-sources-table" aria-busy="true" aria-label="Sources (loading)">
        <SourcesHead withActions={canManage} />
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
              {canManage && (
                <Table.Td className="ui-cell-actions">
                  <span className="ui-sk ui-sk-text">Edit Del</span>
                </Table.Td>
              )}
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
        description={
          canManage
            ? "Add the websites and videos the Research Agent should read, one link at a time or many from a file."
            : "A Marketing Head or an Admin adds the websites and videos the Research Agent reads."
        }
        action={
          canManage ? (
            <Button
              variant="default"
              leftSection={<IconPlus size={18} stroke={1.75} aria-hidden="true" />}
              onClick={() => setDialogOpen(true)}
            >
              Add source
            </Button>
          ) : undefined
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
        <SourcesHead withActions={canManage} />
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
                {canManage && (
                  <Table.Td className="ui-cell-actions">
                    <div className="ui-row-actions">
                      <IconButton label="Edit source" onClick={() => openEdit(s)}>
                        <IconPencil size={18} stroke={1.75} aria-hidden="true" />
                      </IconButton>
                      <IconButton label="Delete source" danger onClick={() => setToDelete(s)}>
                        <IconTrash size={18} stroke={1.75} aria-hidden="true" />
                      </IconButton>
                    </div>
                  </Table.Td>
                )}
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
        description={
          canManage
            ? "Websites and videos the Research Agent reads first, before it searches the wider web."
            : "Websites and videos the Research Agent reads first, before it searches the wider web. A Marketing Head or an Admin adds and removes them."
        }
        refresh={{ label: "Refresh sources", onClick: reload, loading }}
        actions={
          canManage ? (
            <Button
              leftSection={<IconPlus size={18} stroke={1.75} aria-hidden="true" />}
              onClick={() => setDialogOpen(true)}
            >
              Add source
            </Button>
          ) : undefined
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

      <Modal opened={dialogOpen} onClose={() => !saving && resetDialog()} title="Add a source" size={560} centered>
        <p className="ui-source-dialog-note">
          The Research Agent reads these links for {industry} topics before it searches the web, and the Video Agent
          reads the YouTube channels.
        </p>
        <form
          className="ui-asset-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (addMode === "link") handleAddLink();
            else handleImport();
          }}
        >
          <ChoiceBar<AddMode>
            label="How to add"
            value={addMode}
            onChange={(v) => {
              setAddMode(v);
              setLinkError(null);
            }}
            options={[
              { value: "link", label: "One link" },
              { value: "file", label: "Many links from a file" },
            ]}
          />

          {addMode === "link" ? (
            <SourceLinkFields
              idPrefix="add"
              draft={draft}
              onChange={(next) => {
                setDraft(next);
                setLinkError(null);
              }}
              error={linkError}
              disabled={saving}
              categories={categories}
            />
          ) : (
            <>
              <div className="ui-asset-field">
                <span className="ui-field-label">
                  File <span className="ui-field-required">*</span>
                </span>
                <FileDropzone
                  file={file}
                  onChange={setFile}
                  accept={ACCEPT}
                  disabled={saving}
                  hint="Excel, CSV, Word, PDF or text that lists the links"
                  meta={file ? `${(file.name.split(".").pop() ?? "").toUpperCase()} · ${formatBytes(file.size)}` : undefined}
                  preview={file ? fileIcon(file.name) : undefined}
                />
              </div>

              <p className="ui-field-hint">
                We read every link in the file and add each one as its own source; the file itself isn't kept.
                Categories come from the file: a Category column, a heading above a group of links, or the sheet
                name. Links with none go under “Uncategorized”.
              </p>
            </>
          )}

          <div className="ui-dialog-footer">
            <p className="ui-dialog-footer-note">
              Fields marked <span className="ui-field-required">*</span> are required.
            </p>
            <Button type="button" variant="default" onClick={resetDialog} disabled={saving}>
              Cancel
            </Button>
            {addMode === "link" ? (
              <Button type="submit" loading={saving} leftSection={<IconPlus size={18} stroke={1.75} aria-hidden="true" />}>
                Add source
              </Button>
            ) : (
              <Button type="submit" loading={saving} leftSection={<IconUpload size={18} stroke={1.75} aria-hidden="true" />}>
                Import links
              </Button>
            )}
          </div>
        </form>
      </Modal>

      <Modal opened={toEdit !== null} onClose={() => !editSaving && closeEdit()} title="Edit source" size={560} centered>
        <p className="ui-source-dialog-note">
          The agents use the new link from their next run. Topics and posts already made from this source stay as
          they are.
        </p>
        <form
          className="ui-asset-form"
          onSubmit={(e) => {
            e.preventDefault();
            handleEdit();
          }}
        >
          <SourceLinkFields
            idPrefix="edit"
            draft={editDraft}
            onChange={(next) => {
              setEditDraft(next);
              setEditError(null);
            }}
            error={editError}
            disabled={editSaving}
            categories={categories}
          />
          <div className="ui-dialog-footer">
            <p className="ui-dialog-footer-note">
              Fields marked <span className="ui-field-required">*</span> are required.
            </p>
            <Button type="button" variant="default" onClick={closeEdit} disabled={editSaving}>
              Cancel
            </Button>
            <Button
              type="submit"
              loading={editSaving}
              leftSection={<IconDeviceFloppy size={18} stroke={1.75} aria-hidden="true" />}
            >
              Save changes
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        opened={toDelete !== null}
        title="Delete this source?"
        confirmLabel="Delete source"
        danger
        loading={deleting}
        onConfirm={handleDelete}
        onClose={() => !deleting && setToDelete(null)}
      >
        {toDelete && (
          <>
            The agents will stop reading <strong>{toDelete.url}</strong> ({typeInfo(toDelete.source_type).label},{" "}
            {toDelete.category}). Topics and posts already made from it stay as they are.
          </>
        )}
      </ConfirmDialog>
    </>
  );
}

function SourcesHead({ withActions }: { withActions: boolean }) {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th>Type</Table.Th>
        <Table.Th>Category</Table.Th>
        <Table.Th>Name / URL</Table.Th>
        <Table.Th>Added</Table.Th>
        {withActions && (
          <Table.Th className="ui-cell-actions">
            <span className="sr-only">Actions</span>
          </Table.Th>
        )}
      </Table.Tr>
    </Table.Thead>
  );
}

/** Link, type and category of one source: the "One link" way of adding a source, and the Edit source dialog. */
function SourceLinkFields({
  idPrefix,
  draft,
  onChange,
  error,
  disabled,
  categories,
}: {
  idPrefix: string;
  draft: LinkDraft;
  onChange: (next: LinkDraft) => void;
  error: string | null;
  disabled: boolean;
  categories: string[];
}) {
  const hintId = `${idPrefix}-source-category-hint`;
  return (
    <>
      <div className="ui-asset-field">
        <TextInput
          label="Link"
          placeholder="https://www.microsoft.com/en-us/microsoft-fabric/blog/"
          value={draft.url}
          onChange={(e) => onChange({ ...draft, url: e.currentTarget.value })}
          error={error}
          disabled={disabled}
          required
          data-autofocus
          inputMode="url"
          autoComplete="off"
          leftSection={<IconLink size={16} stroke={1.75} aria-hidden="true" />}
        />
      </div>
      <div className="ui-asset-field">
        <Select
          label="Type"
          data={LINK_TYPE_OPTIONS}
          value={draft.type}
          onChange={(v) => onChange({ ...draft, type: v ?? AUTO_TYPE })}
          disabled={disabled}
          allowDeselect={false}
          rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
        />
      </div>
      <div className="ui-asset-field">
        <Autocomplete
          label="Category"
          placeholder="e.g. Microsoft Fabric"
          data={categories}
          value={draft.category}
          onChange={(v) => onChange({ ...draft, category: v })}
          disabled={disabled}
          aria-describedby={hintId}
        />
        <p className="ui-field-hint" id={hintId}>
          Pick a category already in the list or type a new one. Left empty, the link goes under “Uncategorized”.
        </p>
      </div>
      <p className="ui-field-hint">
        YouTube links can only be YouTube sources. LinkedIn pages are listed but never read automatically.
      </p>
    </>
  );
}
