import { useCallback, useEffect, useMemo, useState } from "react";
import { Button, Modal, TextInput } from "@mantine/core";
import { DateTimePicker } from "@mantine/dates";
import {
  IconBrandLinkedin,
  IconCalendarEvent,
  IconCalendarOff,
  IconCircleCheck,
  IconDownload,
  IconExternalLink,
  IconFilterOff,
  IconMoodEmpty,
  IconRefresh,
  IconSend,
  IconWorld,
  type Icon,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { formatDate, formatDateTime, formatTime } from "../lib/format";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import ImageLightbox from "../components/ImageLightbox";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { SectionCard } from "../components/ui/SectionCard";
import { SearchField } from "../components/ui/SearchField";
import { ChoiceBar } from "../components/ui/ChoiceBar";
import { FreshnessIndicator } from "../components/ui/FreshnessIndicator";
import { StatusChip } from "../components/ui/StatusChip";
import { Chip } from "../components/ui/Chip";
import { ImageFrame } from "../components/ui/ImageFrame";
import { CopyCaptionButton } from "../components/ui/CopyCaptionButton";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { IconButton } from "../components/ui/IconButton";

const PLATFORM_ICON: Record<string, Icon> = { LinkedIn: IconBrandLinkedin };
const POLL_MS = 20_000;
const ALL = "all";
const FILTERS = [
  { value: ALL, label: "All" },
  { value: "Ready to post", label: "Ready to post" },
  { value: "Scheduled", label: "Scheduled" },
  { value: "Posted", label: "Posted" },
];

type LoadResult = { items: api.SelectedContentItem[] | null; error: string | null };

async function fetchApproved(): Promise<LoadResult> {
  try {
    return { items: await api.listSelectedContent("IT"), error: null };
  } catch (err) {
    return { items: null, error: err instanceof ApiError ? err.message : "Failed to load approved posts." };
  }
}

// The current IST wall-clock time as "YYYY-MM-DD HH:mm:ss": what the picker takes as its earliest choice.
const nowInIst = () => new Date().toLocaleString("sv-SE", { timeZone: "Asia/Kolkata" });

const fullText = (item: api.SelectedContentItem) =>
  [item.caption, item.hashtags.join(" ")].filter(Boolean).join("\n\n");

export default function Approved() {
  const { token } = useAuth();
  const [items, setItems] = useState<api.SelectedContentItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [now, setNow] = useState(() => Date.now());

  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState(ALL);
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);

  const [postNow, setPostNow] = useState<api.SelectedContentItem | null>(null);
  const [postUrl, setPostUrl] = useState("");
  const [scheduling, setScheduling] = useState<api.SelectedContentItem | null>(null);
  const [when, setWhen] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState<api.SelectedContentItem | null>(null);
  const [busy, setBusy] = useState(false);

  const applyLoaded = useCallback((result: LoadResult, silent: boolean) => {
    if (result.error) {
      if (!silent) notify.error({ title: "Could not load approved posts", message: result.error });
      setLoadError(result.error);
    } else {
      setItems(result.items);
      setLoadError(null);
      setUpdatedAt(new Date());
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    let cancelled = false;
    const run = (silent: boolean) =>
      fetchApproved().then((result) => {
        if (!cancelled) {
          applyLoaded(result, silent);
          setNow(Date.now());
        }
      });
    run(false);
    const interval = setInterval(() => run(true), POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [applyLoaded]);

  function reload() {
    setLoading(true);
    fetchApproved().then((result) => {
      applyLoaded(result, false);
      setNow(Date.now());
    });
  }

  const all = useMemo(() => items ?? [], [items]);
  const counts = useMemo(() => {
    const c: Record<string, number> = { [ALL]: all.length };
    for (const i of all) c[i.status] = (c[i.status] ?? 0) + 1;
    return c;
  }, [all]);
  const q = query.trim().toLowerCase();
  const visible = all.filter(
    (i) => (filter === ALL || i.status === filter) && (!q || `${i.topic_name ?? ""} ${i.caption}`.toLowerCase().includes(q)),
  );
  const showSkeleton = loading && items === null;

  function openPostNow(item: api.SelectedContentItem) {
    setPostNow(item);
    setPostUrl("");
  }

  function openSchedule(item: api.SelectedContentItem) {
    setScheduling(item);
    setWhen(null);
  }

  async function handleMarkPosted() {
    if (!token || !postNow) return;
    setBusy(true);
    try {
      await api.markPosted(token, postNow.post_id, postNow.platform ?? "LinkedIn", postUrl.trim() || undefined);
      notify.success({ title: "Marked as posted", message: `"${postNow.topic_name ?? "The post"}" is recorded as posted.` });
      setPostNow(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Could not mark this as posted",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleSchedule() {
    if (!token || !scheduling || !when) return;
    setBusy(true);
    try {
      await api.schedulePost(token, scheduling.post_id, scheduling.platform ?? "LinkedIn", when.slice(0, 16));
      notify.success({
        title: "Scheduled",
        message: `You'll get a reminder at ${when.slice(0, 16).replace(" ", ", ")} IST.`,
      });
      setScheduling(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Could not schedule this post",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelSchedule() {
    if (!token || !cancelling) return;
    setBusy(true);
    try {
      await api.unschedulePost(token, cancelling.post_id, cancelling.platform ?? "LinkedIn");
      notify.neutral({ title: "Schedule removed", message: "The post is ready to post again." });
      setCancelling(null);
      reload();
    } catch (err) {
      notify.error({
        title: "Could not remove the schedule",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  let content;
  if (showSkeleton) {
    content = (
      <div className="ui-approved-grid" aria-busy="true">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="ui-asset-card" aria-hidden="true">
            <div className="ui-asset-preview" />
            <div className="ui-asset-body">
              <p className="ui-asset-name">
                <span className="ui-sk ui-sk-text">Enterprise voice agents with Microsoft Foundry</span>
              </p>
              <span className="ui-sk ui-sk-text">A caption that describes the post in a couple of lines.</span>
            </div>
            <div className="ui-asset-foot">
              <span className="ui-sk ui-sk-text">Approved 1 Dec 2026</span>
            </div>
          </div>
        ))}
      </div>
    );
  } else if (loadError && items === null) {
    content = (
      <Notice
        tone="error"
        action={
          <Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />} onClick={reload}>
            Retry
          </Button>
        }
      >
        Couldn't load approved posts. {loadError}
      </Notice>
    );
  } else if (all.length === 0) {
    content = (
      <EmptyPanel
        compact
        icon={IconMoodEmpty}
        title="Nothing is approved yet."
        description="Posts show up here once the Director approves them. Then anyone can post them or schedule them."
      />
    );
  } else if (visible.length === 0) {
    content = (
      <EmptyPanel
        compact
        icon={IconFilterOff}
        title="No posts match."
        description="Try another word or status."
        action={
          <Button
            variant="default"
            onClick={() => {
              setQuery("");
              setFilter(ALL);
            }}
          >
            Show all posts
          </Button>
        }
      />
    );
  } else {
    content = (
      <div className="ui-approved-grid">
        {visible.map((item) => {
          const PlatformIcon = PLATFORM_ICON[item.platform ?? ""] ?? IconWorld;
          const due = item.status === "Scheduled" && item.scheduled_for !== null && new Date(item.scheduled_for).getTime() <= now;
          return (
            <article key={item.id} className="ui-approved-card" aria-label={`${item.topic_name ?? "Post"}, ${item.status}`}>
              <ImageFrame
                src={item.image_url ? api.imageUrl(item.image_url) : null}
                alt={item.topic_name ?? "Post image"}
                placeholderText={item.image_text}
                onOpen={item.image_url ? () => setLightboxSrc(api.imageUrl(item.image_url!)) : undefined}
              />
              <div className="ui-approved-body">
                <div className="ui-approved-top">
                  <StatusChip kind="post" value={item.status} />
                  {due && <StatusChip tone="danger" label="Due now" withIcon={false} />}
                  <span className="ui-platform">
                    <PlatformIcon size={16} stroke={1.75} aria-hidden="true" />
                    {item.platform}
                  </span>
                  <Chip>v{item.version_number}</Chip>
                </div>
                <h3 className="ui-approved-title">{item.topic_name ?? "(topic removed)"}</h3>
                <p className="ui-approved-caption">{item.caption}</p>
                {item.hashtags.length > 0 && <p className="ui-approved-tags">{item.hashtags.join(" ")}</p>}
                <p className="ui-approved-meta">
                  {item.status === "Scheduled" && item.scheduled_for
                    ? `Scheduled for ${formatDateTime(item.scheduled_for)}`
                    : item.status === "Posted" && item.posted_at
                      ? `Posted ${formatDateTime(item.posted_at)}`
                      : `Approved ${formatDate(item.chosen_at)}`}
                  {item.chosen_by ? ` · created by ${item.chosen_by}` : ""}
                </p>
              </div>
              <div className="ui-approved-foot">
                <div className="ui-approved-tools">
                  <CopyCaptionButton value={fullText(item)} label="Copy caption and hashtags" />
                  {item.status === "Scheduled" && (
                    <IconButton label="Cancel schedule" onClick={() => setCancelling(item)}>
                      <IconCalendarOff size={18} stroke={1.75} aria-hidden="true" />
                    </IconButton>
                  )}
                </div>
                <div className="ui-approved-actions">
                  {item.status === "Posted" ? (
                    item.post_url && (
                      <Button
                        component="a"
                        href={item.post_url}
                        target="_blank"
                        rel="noreferrer"
                        variant="default"
                        size="sm"
                        leftSection={<IconExternalLink size={18} stroke={1.75} aria-hidden="true" />}
                      >
                        View post
                      </Button>
                    )
                  ) : (
                    <>
                      <Button
                        variant="default"
                        size="sm"
                        leftSection={<IconCalendarEvent size={18} stroke={1.75} aria-hidden="true" />}
                        onClick={() => openSchedule(item)}
                      >
                        {item.status === "Scheduled" ? "Change time" : "Schedule"}
                      </Button>
                      <Button size="sm" leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />} onClick={() => openPostNow(item)}>
                        Post now
                      </Button>
                    </>
                  )}
                </div>
              </div>
            </article>
          );
        })}
      </div>
    );
  }

  return (
    <>
      <PageHeader
        icon={IconCircleCheck}
        eyebrow="Review"
        title="Approved"
        description="Posts the Director approved. Anyone can post them now or schedule them."
        meta={
          <FreshnessIndicator state={updatedAt ? "fresh" : "none"} loading={showSkeleton}>
            {updatedAt ? `Updated ${formatTime(updatedAt, { seconds: true })}` : "Not loaded yet"}
          </FreshnessIndicator>
        }
        refresh={{ label: "Refresh approved posts", onClick: reload, loading }}
      />
      <PageBody>
        <SectionCard
          title="Approved posts"
          count={showSkeleton ? undefined : all.length}
          caption="A schedule sets a reminder for the IST time you pick. The app doesn't post to LinkedIn itself yet: you post it there and confirm here."
          busy={loading}
          actions={<SearchField value={query} onChange={setQuery} placeholder="Search posts" />}
        >
          {!showSkeleton && all.length > 0 && (
            <div className="ui-assets-filters">
              <ChoiceBar
                variant="pills"
                showCheck={false}
                label="Filter posts by status"
                value={filter}
                onChange={setFilter}
                options={FILTERS.map((f) => ({
                  value: f.value,
                  ariaLabel: `${f.label}, ${counts[f.value] ?? 0}`,
                  label: (
                    <>
                      <span className="ui-choice-count" aria-hidden="true">
                        {counts[f.value] ?? 0}
                      </span>
                      {f.label}
                    </>
                  ),
                }))}
              />
            </div>
          )}
          {content}
        </SectionCard>
      </PageBody>

      <ImageLightbox src={lightboxSrc} onClose={() => setLightboxSrc(null)} />

      <Modal opened={postNow !== null} onClose={() => !busy && setPostNow(null)} title="Post now" size={560} centered>
        {postNow && (
          <>
            <p className="ui-source-dialog-note">
              The app doesn't post to LinkedIn itself yet. Copy the post, publish it on LinkedIn, then confirm here so
              everyone knows it's done.
            </p>
            <ol className="ui-postnow-steps">
              <li>
                <span>Copy the caption and hashtags.</span>
                <CopyCaptionButton value={fullText(postNow)} label="Copy caption and hashtags" />
              </li>
              {postNow.image_url && (
                <li>
                  <span>Download the image.</span>
                  <Button
                    component="a"
                    href={api.imageUrl(postNow.image_url)}
                    target="_blank"
                    rel="noreferrer"
                    download
                    variant="default"
                    leftSection={<IconDownload size={18} stroke={1.75} aria-hidden="true" />}
                  >
                    Open image
                  </Button>
                </li>
              )}
              <li>
                <span>Publish it on LinkedIn.</span>
                <Button
                  component="a"
                  href="https://www.linkedin.com/feed/"
                  target="_blank"
                  rel="noreferrer"
                  variant="default"
                  leftSection={<IconBrandLinkedin size={18} stroke={1.75} aria-hidden="true" />}
                >
                  Open LinkedIn
                </Button>
              </li>
            </ol>
            <TextInput
              label="Link to the post"
              description="Optional. Paste it after publishing so others can open it."
              placeholder="https://www.linkedin.com/feed/update/…"
              value={postUrl}
              onChange={(e) => setPostUrl(e.currentTarget.value)}
            />
            <div className="ui-dialog-footer">
              <Button variant="default" onClick={() => setPostNow(null)} disabled={busy}>
                Cancel
              </Button>
              <Button loading={busy} leftSection={<IconCircleCheck size={18} stroke={1.75} aria-hidden="true" />} onClick={handleMarkPosted}>
                I posted it
              </Button>
            </div>
          </>
        )}
      </Modal>

      <Modal opened={scheduling !== null} onClose={() => !busy && setScheduling(null)} title="Schedule" size={480} centered>
        <p className="ui-source-dialog-note">
          Pick the time you plan to post "{scheduling?.topic_name ?? "this post"}". Times are in IST. You and the post's
          owner get a reminder then.
        </p>
        <DateTimePicker
          label="Post at (IST)"
          placeholder="Pick a date and time"
          valueFormat="D MMM YYYY, HH:mm"
          value={when}
          onChange={setWhen}
          minDate={nowInIst()}
          withSeconds={false}
          required
          data-autofocus
        />
        <div className="ui-dialog-footer">
          <Button variant="default" onClick={() => setScheduling(null)} disabled={busy}>
            Cancel
          </Button>
          <Button
            loading={busy}
            disabled={!when}
            leftSection={<IconCalendarEvent size={18} stroke={1.75} aria-hidden="true" />}
            onClick={handleSchedule}
          >
            Schedule
          </Button>
        </div>
      </Modal>

      <ConfirmDialog
        opened={cancelling !== null}
        title="Cancel the schedule?"
        confirmLabel="Cancel schedule"
        loading={busy}
        onClose={() => !busy && setCancelling(null)}
        onConfirm={handleCancelSchedule}
      >
        "{cancelling?.topic_name ?? "This post"}" stays approved and goes back to Ready to post. Nothing is deleted.
      </ConfirmDialog>
    </>
  );
}
