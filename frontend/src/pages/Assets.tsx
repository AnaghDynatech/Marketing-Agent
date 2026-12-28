import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Button, Textarea, TextInput, Tooltip } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import {
  IconAlertTriangle,
  IconCheck,
  IconCircleCheck,
  IconEye,
  IconExternalLink,
  IconFile,
  IconFileTypePdf,
  IconFilterOff,
  IconPhoto,
  IconPhotoOff,
  IconSparkles,
  IconTrash,
  IconUpload,
  IconX,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { formatDate } from "../lib/format";
import { placementStatusValue } from "../lib/status";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import ImageLightbox from "../components/ImageLightbox";
import { DescriptionStrength } from "../components/DescriptionStrength";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { SectionCard } from "../components/ui/SectionCard";
import { SearchField } from "../components/ui/SearchField";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { FileDropzone } from "../components/ui/FileDropzone";
import { Notice } from "../components/ui/Notice";
import { Chip } from "../components/ui/Chip";
import { StatusChip } from "../components/ui/StatusChip";
import { IconButton } from "../components/ui/IconButton";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";

const FALLBACK_TYPES = ["logo", "badge", "icon", "person", "background", "font", "voice_guide", "other"];
const ACCEPT = "image/*,.svg,.ttf,.otf,.woff,.woff2,.pdf";
const MAX_FILE_BYTES = 10 * 1024 * 1024;
const MAX_DESCRIPTION = 300;
const PREVIEWABLE_EXTENSIONS = new Set(["png", "jpg", "jpeg", "webp", "gif", "bmp", "svg"]);
const FONT_EXTENSIONS = new Set(["ttf", "otf", "woff", "woff2"]);

// "badge1", "final_v2", "logo" ... names that say nothing about what the file shows.
const GENERIC_NAME = /^(badge|logo|icon|image|img|file|asset|final|untitled|new|test)[\s_-]*(v?\d+|final|copy)?(\s*\(\d+\))?$/i;

function typeLabel(value: string): string {
  if (value === "voice_guide") return "Brand guide";
  if (value === "person") return "Person photo";
  const words = value.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Other";
}

function pluralLabel(value: string): string {
  const label = typeLabel(value);
  return label.endsWith("s") ? label : `${label}s`;
}

function extensionOf(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot > -1 ? filename.slice(dot + 1).toLowerCase() : "";
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

type NameHint = { tone: "neutral" | "success" | "warning"; text: string };

function nameHint(name: string): NameHint {
  const clean = name.trim();
  if (!clean) return { tone: "neutral", text: "Short and specific. The Visual Agent matches this against a post's topic." };
  if (clean.length < 3) return { tone: "warning", text: "Use at least 3 characters." };
  if (GENERIC_NAME.test(clean)) return { tone: "warning", text: "Too generic. Say what the file shows." };
  return { tone: "success", text: "Specific and easy for the Visual Agent to match" };
}

type LoadResult = { assets: api.AssetItem[] | null; error: string | null };

async function fetchAssets(): Promise<LoadResult> {
  try {
    return { assets: await api.listAssets(), error: null };
  } catch (err) {
    return { assets: null, error: err instanceof ApiError ? err.message : "Failed to load assets." };
  }
}

export default function Assets() {
  const { token } = useAuth();
  // The browser's copy shows at once; the effect below asks the server for the newest list.
  const [assets, setAssets] = useState(() => api.peekAssets()?.data ?? null);
  const [loading, setLoading] = useState(true);
  const [suggestedTypes, setSuggestedTypes] = useState<string[]>(FALLBACK_TYPES);

  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [dims, setDims] = useState<string | null>(null);
  const previewRef = useRef<string | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [assetType, setAssetType] = useState<string>("badge");
  const [customType, setCustomType] = useState("");
  const [description, setDescription] = useState("");
  const [uploading, setUploading] = useState(false);

  // Live description check (strength + duplicates, from the server) and the AI writer.
  const [assessed, setAssessed] = useState<{ key: string; data: api.DescriptionAssessment } | null>(null);
  const [writing, setWriting] = useState(false);
  const [aiNote, setAiNote] = useState<{ previous: string } | null>(null);

  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);
  const [deletingAsset, setDeletingAsset] = useState<api.AssetItem | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  function applyLoaded(result: LoadResult) {
    if (result.error) notify.error({ title: "Could not load assets", message: result.error });
    else setAssets(result.assets);
    setLoading(false);
  }

  useEffect(() => {
    fetchAssets().then(applyLoaded);
    api
      .getAssetsConfig()
      .then((cfg) => setSuggestedTypes(cfg.suggested_asset_types))
      .catch(() => setSuggestedTypes(FALLBACK_TYPES));
    return () => {
      if (previewRef.current) URL.revokeObjectURL(previewRef.current);
    };
  }, []);

  // Reloads the asset list only (a failed reload keeps the assets shown and says so in a toast).
  function refresh() {
    setLoading(true);
    fetchAssets().then(applyLoaded);
  }

  const finalType = assetType === "other" ? customType.trim() : assetType;
  const liveKey = JSON.stringify([name.trim(), finalType, description.trim()]);
  const [debounced] = useDebouncedValue({ name: name.trim(), type: finalType, description: description.trim() }, 450);
  const checkKey = JSON.stringify([debounced.name, debounced.type, debounced.description]);

  useEffect(() => {
    if (!token || (!debounced.name && !debounced.description)) return;
    let cancelled = false;
    api
      .checkAssetDescription(token, {
        name: debounced.name,
        asset_type: debounced.type,
        description: debounced.description,
      })
      .then((data) => {
        if (!cancelled) setAssessed({ key: checkKey, data });
      })
      .catch(() => {
        /* the live check is advice; the upload still validates on the server */
      });
    return () => {
      cancelled = true;
    };
  }, [token, checkKey, debounced.name, debounced.type, debounced.description]);

  async function writeWithAI() {
    if (!token) return;
    setWriting(true);
    try {
      const res = await api.suggestAssetDescription(token, {
        name: name.trim(),
        asset_type: finalType,
        filename: file?.name ?? null,
        draft: description.trim() || null,
      });
      setAiNote({ previous: description });
      setDescription(res.description);
      setAssessed({ key: JSON.stringify([name.trim(), finalType, res.description.trim()]), data: res.assessment });
    } catch (err) {
      notify.error({
        title: "Couldn't write a description",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setWriting(false);
    }
  }

  function chooseFile(next: File | null) {
    if (next && next.size > MAX_FILE_BYTES) {
      notify.warning({ title: "File too large", message: "Brand assets can be up to 10 MB." });
      return;
    }
    if (previewRef.current) URL.revokeObjectURL(previewRef.current);
    const url = next && PREVIEWABLE_EXTENSIONS.has(extensionOf(next.name)) ? URL.createObjectURL(next) : null;
    previewRef.current = url;
    setFile(next);
    setPreviewUrl(url);
    setDims(null);
  }

  async function handleUpload(e: FormEvent) {
    e.preventDefault();
    if (!token || !file) {
      notify.warning({ title: "No file selected", message: "Please choose a file to upload." });
      return;
    }
    if (name.trim().length < 3) {
      notify.warning({
        title: "Name too short",
        message: "Give this asset a short, specific name (at least 3 characters) - see the examples beside the form.",
      });
      return;
    }
    if (!finalType) {
      notify.warning({ title: "Type required", message: "Choose or enter an asset type." });
      return;
    }
    if (!description.trim()) {
      notify.warning({
        title: "Description required",
        message: "Say when this asset should be used - see the examples beside the form.",
      });
      return;
    }

    setUploading(true);
    try {
      await api.uploadAsset(token, file, name.trim(), finalType, description.trim());
      notify.success({ title: "Asset uploaded", message: name.trim() });
      chooseFile(null);
      setName("");
      setDescription("");
      setAiNote(null);
      setAssessed(null);
      fetchAssets().then(applyLoaded);
    } catch (err) {
      notify.error({
        title: "Upload failed",
        message: err instanceof ApiError ? err.message : "Upload failed.",
      });
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(asset: api.AssetItem) {
    if (!token) return;
    setDeleteBusy(true);
    try {
      await api.deleteAsset(token, asset.id);
      notify.neutral({ title: "Asset deleted", message: "Removed from the brand asset library." });
      setDeletingAsset(null);
      fetchAssets().then(applyLoaded);
    } catch (err) {
      notify.error({
        title: "Could not delete this asset",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setDeleteBusy(false);
    }
  }

  function openAsset(asset: api.AssetItem) {
    const url = api.imageUrl(asset.file_url);
    if (PREVIEWABLE_EXTENSIONS.has(asset.file_extension)) setLightboxSrc(url);
    else window.open(url, "_blank", "noopener,noreferrer");
  }

  const all = useMemo(() => assets ?? [], [assets]);
  // Skeletons only before the first load; a Refresh keeps the assets on screen while they reload.
  const showSkeleton = loading && assets === null;
  const typeCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const a of all) counts.set(a.asset_type, (counts.get(a.asset_type) ?? 0) + 1);
    return counts;
  }, [all]);
  const q = query.trim().toLowerCase();
  const visible = all.filter(
    (a) =>
      (typeFilter === "all" || a.asset_type === typeFilter) &&
      (!q || `${a.name} ${a.description} ${typeLabel(a.asset_type)}`.toLowerCase().includes(q)),
  );
  const filterOptions = [
    { value: "all", label: "All", count: all.length },
    ...Array.from(typeCounts.entries()).map(([value, count]) => ({ value, label: pluralLabel(value), count })),
  ];

  const stale = assessed?.key !== liveKey;
  const live = assessed && description.trim() ? assessed.data : null;
  const conflict = assessed && !stale ? assessed.data.name_conflict : null;
  const hint: NameHint = conflict
    ? { tone: "warning", text: `Another asset is already named “${conflict.name}”. Use a name that tells them apart.` }
    : nameHint(name);
  const fileExt = file ? extensionOf(file.name) : "";
  const fileMeta = file
    ? [fileExt.toUpperCase() || "FILE", dims, formatBytes(file.size)].filter(Boolean).join(" · ")
    : undefined;
  const typeOptions = suggestedTypes.map((t) => ({ value: t, label: typeLabel(t) }));
  const hasFilters = typeFilter !== "all" || q !== "";

  let library;
  if (showSkeleton) {
    library = (
      <div className="ui-asset-grid" aria-busy="true">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="ui-asset-card" aria-hidden="true">
            <div className="ui-asset-preview" />
            <div className="ui-asset-body">
              <p className="ui-asset-name">
                <span className="ui-sk ui-sk-text">Microsoft Solutions Partner</span>
              </p>
              <span className="ui-sk ui-sk-text">Badge · Auto-placement</span>
              <p className="ui-asset-description">
                <span className="ui-sk ui-sk-text">Only for posts about our Microsoft partnership or certifications.</span>
              </p>
            </div>
            <div className="ui-asset-foot">
              <span className="ui-sk ui-sk-text">Added 1 Dec 2026</span>
            </div>
          </div>
        ))}
      </div>
    );
  } else if (all.length === 0) {
    library = (
      <EmptyPanel
        compact
        icon={IconPhotoOff}
        title="No brand assets yet."
        description="Upload logos and badges so the Visual Agent can place them exactly."
        action={
          <Button variant="default" leftSection={<IconUpload size={18} stroke={1.75} aria-hidden="true" />} onClick={() => nameRef.current?.focus()}>
            Upload an asset
          </Button>
        }
      />
    );
  } else if (visible.length === 0) {
    library = (
      <EmptyPanel
        compact
        icon={IconFilterOff}
        title="No assets match."
        description="Try another word or type."
        action={
          <Button
            variant="default"
            onClick={() => {
              setQuery("");
              setTypeFilter("all");
            }}
          >
            Show all assets
          </Button>
        }
      />
    );
  } else {
    library = (
      <div className="ui-asset-grid">
        {visible.map((a) => (
          <AssetCard key={a.id} asset={a} onOpen={() => openAsset(a)} onDelete={() => setDeletingAsset(a)} />
        ))}
      </div>
    );
  }

  return (
    <>
      <PageHeader
        icon={IconPhoto}
        eyebrow="Library"
        title="Brand assets"
        description="Logos, badges, icons and fonts the Visual Agent may place. Files are used exactly as uploaded — never redrawn."
        refresh={{ label: "Refresh assets", onClick: refresh, loading }}
      />
      <PageBody>
        <div className="ui-assets-layout">
          <SectionCard title="Upload an asset" caption="Image, SVG, font or PDF brand guide · up to 10 MB" busy={uploading}>
            <form className="ui-asset-form" onSubmit={handleUpload} noValidate>
              <FileDropzone
                file={file}
                onChange={chooseFile}
                accept={ACCEPT}
                disabled={uploading}
                hint="Image, SVG, font or PDF brand guide"
                meta={fileMeta}
                preview={
                  previewUrl ? (
                    <img
                      src={previewUrl}
                      alt=""
                      onLoad={(e) => setDims(`${e.currentTarget.naturalWidth} × ${e.currentTarget.naturalHeight}`)}
                    />
                  ) : FONT_EXTENSIONS.has(fileExt) ? (
                    <span aria-hidden="true">Aa</span>
                  ) : fileExt === "pdf" ? (
                    <IconFileTypePdf size={26} stroke={1.75} aria-hidden="true" />
                  ) : (
                    <IconFile size={26} stroke={1.75} aria-hidden="true" />
                  )
                }
              />

              <div className="ui-asset-field">
                <TextInput
                  ref={nameRef}
                  label="Name"
                  placeholder='e.g. "Microsoft Solutions Partner badge"'
                  value={name}
                  onChange={(e) => setName(e.currentTarget.value)}
                  required
                  aria-describedby="asset-name-hint"
                />
                <p className="ui-field-hint" id="asset-name-hint" data-tone={hint.tone}>
                  {hint.tone === "success" && <IconCircleCheck size={16} stroke={1.75} aria-hidden="true" />}
                  {hint.tone === "warning" && <IconAlertTriangle size={16} stroke={1.75} aria-hidden="true" />}
                  {hint.text}
                </p>
              </div>

              <div className="ui-asset-field">
                <span className="ui-field-label" id="asset-type-label">
                  Type
                </span>
                <ChoiceBar
                  variant="pills"
                  label="Asset type"
                  value={assetType}
                  onChange={setAssetType}
                  options={typeOptions}
                />
                {assetType === "other" && (
                  <TextInput
                    mt={10}
                    aria-label="Custom type name"
                    placeholder="Name this type, e.g. Watermark"
                    value={customType}
                    onChange={(e) => setCustomType(e.currentTarget.value)}
                  />
                )}
              </div>

              <div className="ui-asset-field">
                <div className="ui-asset-field-head">
                  <label className="ui-field-label" htmlFor="asset-description">
                    When should it be used? <span className="ui-field-required">*</span>
                  </label>
                  <Tooltip label="Add a name first. The AI writes from it." disabled={name.trim().length >= 3} withinPortal>
                    <span>
                      <Button
                        variant="default"
                        size="sm"
                        loading={writing}
                        disabled={name.trim().length < 3 || uploading}
                        leftSection={<IconSparkles size={16} stroke={1.75} aria-hidden="true" />}
                        onClick={writeWithAI}
                      >
                        {description.trim() ? "Improve with AI" : "Write with AI"}
                      </Button>
                    </span>
                  </Tooltip>
                </div>
                <div className="ui-counted">
                  <Textarea
                    id="asset-description"
                    aria-label="When should it be used?"
                    aria-describedby="asset-description-strength"
                    placeholder='e.g. "Only for posts about our Microsoft partnership or certifications."'
                    autosize
                    minRows={3}
                    maxRows={7}
                    maxLength={MAX_DESCRIPTION}
                    value={description}
                    onChange={(e) => {
                      setDescription(e.currentTarget.value);
                      setAiNote(null);
                    }}
                    required
                  />
                  <span className="ui-field-count" aria-hidden="true">
                    {description.length} / {MAX_DESCRIPTION}
                  </span>
                </div>
                {aiNote && (
                  <p className="ui-field-hint" data-tone="success" role="status">
                    <IconSparkles size={16} stroke={1.75} aria-hidden="true" />
                    <span>
                      Written by AI from the name and type. Check it fits the file, and edit anything that doesn't.{" "}
                      <button
                        type="button"
                        className="ui-inline-link"
                        onClick={() => {
                          setDescription(aiNote.previous);
                          setAiNote(null);
                        }}
                      >
                        Undo
                      </button>
                    </span>
                  </p>
                )}
                {live ? (
                  <DescriptionStrength assessment={live} stale={stale} describedById="asset-description-strength" />
                ) : (
                  <p className="ui-field-hint" id="asset-description-strength">
                    Say which posts it is for and when not to use it, or let the AI write it.
                  </p>
                )}
              </div>

              <Notice title="Names the Visual Agent can find">
                <ul className="ui-naming-examples">
                  <li>
                    <span className="ui-naming-tag" data-tone="good">
                      <IconCheck size={16} stroke={1.75} aria-hidden="true" />
                      Good
                    </span>
                    <span>“Microsoft Solutions Partner badge”, “DynaTech logo, white version”</span>
                  </li>
                  <li>
                    <span className="ui-naming-tag" data-tone="avoid">
                      <IconX size={16} stroke={1.75} aria-hidden="true" />
                      Avoid
                    </span>
                    <span>“badge1”, “final_v2”, or common words like “cloud” that match too many posts</span>
                  </li>
                </ul>
              </Notice>

              <div className="ui-form-footer">
                <p className="ui-form-note">
                  Fields marked <span className="ui-field-required">*</span> are required.
                </p>
                <Button
                  type="submit"
                  size="md"
                  loading={uploading}
                  leftSection={<IconUpload size={18} stroke={1.75} aria-hidden="true" />}
                >
                  Upload asset
                </Button>
              </div>
            </form>
          </SectionCard>

          <SectionCard
            title="Library"
            count={showSkeleton ? undefined : all.length}
            caption="Assets marked Auto-placement can be added to images by the Visual Agent."
            busy={loading}
            actions={<SearchField value={query} onChange={setQuery} placeholder="Search assets" />}
          >
            {!showSkeleton && all.length > 0 && (
              <div className="ui-assets-filters">
                <ChoiceBar
                  variant="pills"
                  showCheck={false}
                  label="Filter assets by type"
                  value={typeFilter}
                  onChange={setTypeFilter}
                  options={filterOptions.map((o) => ({
                    value: o.value,
                    ariaLabel: `${o.label}, ${o.count}`,
                    label: (
                      <>
                        <span className="ui-choice-count" aria-hidden="true">
                          {o.count}
                        </span>
                        {o.label}
                      </>
                    ),
                  }))}
                />
              </div>
            )}
            {library}
            {hasFilters && visible.length > 0 && (
              <p className="ui-assets-filter-note">
                Showing {visible.length} of {all.length} assets
              </p>
            )}
          </SectionCard>
        </div>
      </PageBody>

      <ImageLightbox src={lightboxSrc} onClose={() => setLightboxSrc(null)} />

      <ConfirmDialog
        opened={deletingAsset !== null}
        title="Delete asset"
        confirmLabel="Delete asset"
        danger
        loading={deleteBusy}
        onClose={() => !deleteBusy && setDeletingAsset(null)}
        onConfirm={() => deletingAsset && handleDelete(deletingAsset)}
      >
        Delete “{deletingAsset?.name}”? Posts that already use it keep their images. This can't be undone.
      </ConfirmDialog>
    </>
  );
}

function AssetCard({ asset, onOpen, onDelete }: { asset: api.AssetItem; onOpen: () => void; onDelete: () => void }) {
  const previewable = PREVIEWABLE_EXTENSIONS.has(asset.file_extension);
  const placement = placementStatusValue(asset.is_auto_compositable);
  return (
    <article className="ui-asset-card">
      <div className="ui-asset-preview">
        {asset.file_extension && <span className="ui-asset-ext">{asset.file_extension}</span>}
        {previewable ? (
          <img src={api.imageUrl(asset.file_url)} alt={asset.name} loading="lazy" />
        ) : FONT_EXTENSIONS.has(asset.file_extension) ? (
          <FontSample asset={asset} />
        ) : (
          <span className="ui-asset-file-tile" data-kind={asset.file_extension === "pdf" ? "pdf" : undefined} aria-hidden="true">
            {asset.file_extension === "pdf" ? (
              <IconFileTypePdf size={32} stroke={1.75} />
            ) : (
              <IconFile size={28} stroke={1.75} />
            )}
          </span>
        )}
      </div>

      <div className="ui-asset-body">
        <h3 className="ui-asset-name" title={asset.name}>
          {asset.name}
        </h3>
        <div className="ui-asset-chips">
          <Chip>{typeLabel(asset.asset_type)}</Chip>
          <Tooltip
            multiline
            w={280}
            withinPortal
            label={
              asset.is_auto_compositable
                ? "A raster image: the Visual Agent can paste it onto a generated image when the post's topic matches this asset's name and description."
                : "SVG, font and PDF files can't be pasted onto a generated image automatically. They stay here for reference and manual use."
            }
          >
            <span tabIndex={0}>
              <StatusChip kind="placement" value={placement} />
            </span>
          </Tooltip>
        </div>
        {asset.description && (
          <p className="ui-asset-description" title={asset.description}>
            {asset.description}
          </p>
        )}
      </div>

      <div className="ui-asset-foot">
        <span className="ui-asset-added">Added {formatDate(asset.created_at)}</span>
        <div className="ui-asset-actions">
          <IconButton label={previewable ? "Preview asset" : "Open file"} onClick={onOpen}>
            {previewable ? (
              <IconEye size={20} stroke={1.75} aria-hidden="true" />
            ) : (
              <IconExternalLink size={20} stroke={1.75} aria-hidden="true" />
            )}
          </IconButton>
          <IconButton label="Delete asset" danger onClick={onDelete}>
            <IconTrash size={20} stroke={1.75} aria-hidden="true" />
          </IconButton>
        </div>
      </div>
    </article>
  );
}

// "Aa" drawn in the uploaded font itself (loaded once into the page), with the file's name under it.
function FontSample({ asset }: { asset: api.AssetItem }) {
  const family = `asset-font-${asset.id}`;
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const face = new FontFace(family, `url(${api.imageUrl(asset.file_url)})`);
    face
      .load()
      .then((loaded) => {
        if (cancelled) return;
        document.fonts.add(loaded);
        setReady(true);
      })
      .catch(() => {
        /* keep the default font in the sample */
      });
    return () => {
      cancelled = true;
      document.fonts.delete(face);
    };
  }, [family, asset.file_url]);

  const label = (asset.original_filename ?? asset.name).replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");
  return (
    <span className="ui-asset-font">
      <span className="ui-asset-font-sample" style={ready ? { fontFamily: `"${family}", Outfit, sans-serif` } : undefined}>
        Aa
      </span>
      <span className="ui-asset-font-name">{label}</span>
    </span>
  );
}
