import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Button, NumberInput, SegmentedControl, Select, Switch, Textarea, TextInput } from "@mantine/core";
import {
  IconArrowRight,
  IconChevronDown,
  IconChevronUp,
  IconMoodEmpty,
  IconNews,
  IconPencilPlus,
  IconRefresh,
  IconSearch,
  IconSelector,
  IconSparkles,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { getStatus } from "../lib/status";
import { formatDate, formatTime, toDate } from "../lib/format";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { FilterBand, FilterBandSpacer, SectionCard, SectionHeading } from "../components/ui/SectionCard";
import { FreshnessIndicator } from "../components/ui/FreshnessIndicator";
import { Notice } from "../components/ui/Notice";
import { LeftOutLine, ListNotice } from "../components/ui/ListNotice";
import { SummaryBanner, SummaryBannerSkeleton } from "../components/ui/SummaryBanner";
import { StatusChip } from "../components/ui/StatusChip";
import { TopicCard, TopicCardSkeleton } from "../components/ui/TopicCard";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { SearchField } from "../components/ui/SearchField";
import { ListBox, ListBoxRow, ListBoxRowSkeleton } from "../components/ui/ListBox";

const INDUSTRIES = ["IT"];
const MIN_TOPICS_PER_RUN = 1;
const MAX_TOPICS_PER_RUN = 10;
const VISIBLE_TOPICS = 6;
const BANNER_METRICS = ["Status", "Source", "Articles read", "Generated"];

const VERSION_LABELS: Record<api.ResearchMode, string> = {
  classic: "Current version",
  improved: "Improved version",
};
const VERSION_HINTS: Record<api.ResearchMode, string> = {
  classic:
    "Current version: one article per topic, from articles published in the last 15 days. Topics come from the blog sources; when they give too few, a web search fills the rest. Videos are on the Video Agent page.",
  improved:
    "Improved version: each topic is built from all the articles about the same announcement and follows the Marketing team's rules. It never repeats a topic made for this industry in the last 30 days, including topics added by hand. Every topic is a major update (counts for 7 days, with a small score boost) or a minor update (counts for 14 days). When the blog sources give too few topics, a web search fills the rest; a scope judge leaves out topics outside Dynatech's scope, and the top topics are kept by score, equal scores included. Videos are on the Video Agent page.",
};

type LoadState = "loading" | "ready" | "none" | "error";
type RunLoad = { state: LoadState; run: api.ResearchRunResult | null };
type OwnTopicsLoad = { state: LoadState; topics: api.OwnTopic[] };

// Today's run for an industry and version; a 404 means that version has no run yet today.
async function fetchTodaysRun(industry: string, mode: api.ResearchMode): Promise<RunLoad> {
  try {
    return { state: "ready", run: await api.getTodaysTopics(industry, undefined, mode) };
  } catch (err) {
    return { state: err instanceof ApiError && err.status === 404 ? "none" : "error", run: null };
  }
}

async function fetchOwnTopics(industry: string): Promise<OwnTopicsLoad> {
  try {
    return { state: "ready", topics: await api.listOwnTopics(industry) };
  } catch {
    return { state: "error", topics: [] };
  }
}

export default function Dashboard() {
  const { token } = useAuth();

  const [industry, setIndustry] = useState(INDUSTRIES[0]);
  const [topicsPerRun, setTopicsPerRun] = useState<number | string>(10);
  const [forceRefresh, setForceRefresh] = useState(false);
  // Which Research Agent version runs and whose results are shown (for this visit).
  const [mode, setMode] = useState<api.ResearchMode>("classic");
  const modeRef = useRef<api.ResearchMode>("classic");

  // Today's run: loaded on open (so results survive navigation and refresh),
  // replaced by the result of "Generate topics".
  const [result, setResult] = useState<api.ResearchRunResult | null>(null);
  const [runState, setRunState] = useState<LoadState>("loading");
  const [running, setRunning] = useState(false);
  const [showAllTopics, setShowAllTopics] = useState(false);
  const runRequest = useRef(0);

  const [ownTopics, setOwnTopics] = useState<api.OwnTopic[]>([]);
  const [ownState, setOwnState] = useState<LoadState>("loading");
  const [ownQuery, setOwnQuery] = useState("");
  const [refreshing, setRefreshing] = useState(false);

  const [topicName, setTopicName] = useState("");
  const [caption, setCaption] = useState("");
  const [shortBrief, setShortBrief] = useState("");
  const [sourceLink, setSourceLink] = useState("");
  const [submittingTopic, setSubmittingTopic] = useState(false);

  // Apply a load only if no newer load or generate result has landed since.
  const applyRun = useCallback((requestId: number, loaded: RunLoad) => {
    if (requestId !== runRequest.current) return;
    setResult(loaded.run);
    setRunState(loaded.state);
  }, []);

  const applyOwnTopics = useCallback((loaded: OwnTopicsLoad) => {
    setOwnTopics(loaded.topics);
    setOwnState(loaded.state);
  }, []);

  useEffect(() => {
    const requestId = ++runRequest.current;
    fetchTodaysRun(industry, mode).then((loaded) => applyRun(requestId, loaded));
  }, [industry, mode, applyRun]);

  useEffect(() => {
    fetchOwnTopics(industry).then(applyOwnTopics);
  }, [industry, applyOwnTopics]);

  function loadTodaysRun() {
    const requestId = ++runRequest.current;
    setRunState("loading");
    fetchTodaysRun(industry, mode).then((loaded) => applyRun(requestId, loaded));
  }

  function changeMode(value: string) {
    const next: api.ResearchMode = value === "improved" ? "improved" : "classic";
    if (next === mode) return;
    modeRef.current = next;
    setMode(next);
    setRunState("loading");
    setShowAllTopics(false);
  }

  function loadOwnTopics() {
    return fetchOwnTopics(industry).then(applyOwnTopics);
  }

  function changeIndustry(value: string) {
    if (value === industry) return;
    setIndustry(value);
    setRunState("loading");
    setOwnState("loading");
    setShowAllTopics(false);
  }

  function retryOwnTopics() {
    setOwnState("loading");
    loadOwnTopics();
  }

  // The header's Refresh: reads today's saved run and your own topics again. It never runs the Research Agent
  // (that is "Generate topics"). What is on screen stays until the new data lands; if a reload fails, the old
  // data stays and a toast says so (a part that had nothing to show yet shows its error instead).
  function refreshPage() {
    const requestId = ++runRequest.current;
    const hadRun = runState === "ready";
    const hadOwnTopics = ownState === "ready";
    setRefreshing(true);
    Promise.all([fetchTodaysRun(industry, mode), fetchOwnTopics(industry)])
      .then(([run, own]) => {
        if (run.state !== "error" || !hadRun) applyRun(requestId, run);
        if (own.state !== "error" || !hadOwnTopics) applyOwnTopics(own);
        if (run.state === "error" || own.state === "error") {
          notify.error({
            title: "Could not refresh this page",
            message: "Today's run or your topics couldn't be loaded. What was shown before is still on screen; try again in a moment.",
          });
        }
      })
      .finally(() => setRefreshing(false));
  }

  // Fires the request and leaves it running in the background - the page
  // stays usable (and you can navigate away entirely) while a persistent
  // toast tracks progress, same pattern as content/image generation.
  async function handleGenerate(refreshOverride?: boolean) {
    if (!token) return;
    const refresh = refreshOverride ?? forceRefresh;
    if (refreshOverride !== undefined) setForceRefresh(refreshOverride);
    const requestedCount = Math.max(
      MIN_TOPICS_PER_RUN,
      Math.min(MAX_TOPICS_PER_RUN, Number(topicsPerRun) || MIN_TOPICS_PER_RUN),
    );
    setRunning(true);
    const runMode = mode;
    const versionName = VERSION_LABELS[runMode].toLowerCase();

    const notifId = `research-run-${Date.now()}`;
    notify.loading({
      id: notifId,
      title: `Generating topics (${versionName})...`,
      message: "This can take a minute or two (reading the blog sources). Feel free to keep working.",
    });

    try {
      const run = await api.triggerResearch(token, industry, requestedCount, refresh, runMode);
      // Show it only if the same version is still selected (a run can finish after the switch was changed).
      if (modeRef.current === runMode) {
        runRequest.current++; // a slower page-open load must not overwrite this result
        setResult(run);
        setRunState("ready");
        setShowAllTopics(false);
      }
      notify.update({
        id: notifId,
        tone: getStatus("run", run.status).tone,
        autoClose: 6000,
        title: `Topics generated (${versionName})`,
        message: `${run.topics.length} topics ready (${run.status}, ${
          run.from_cache ? "from cache" : "freshly generated"
        })${modeRef.current === runMode ? "" : `. Switch to ${VERSION_LABELS[runMode]} to see them.`}`,
      });
    } catch (err) {
      notify.update({
        id: notifId,
        tone: "danger",
        autoClose: false,
        title: "Generation failed",
        message: err instanceof ApiError ? err.message : "Failed to generate topics.",
      });
    } finally {
      setRunning(false);
    }
  }

  async function handleSubmitOwnTopic(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    if (!caption.trim() || !shortBrief.trim()) {
      notify.warning({
        title: "Caption and short brief required",
        message: "Please fill in both the caption and the short brief.",
      });
      return;
    }
    setSubmittingTopic(true);
    try {
      const created = await api.submitOwnTopic(
        token,
        industry,
        topicName,
        caption.trim(),
        shortBrief.trim(),
        sourceLink || undefined,
      );
      notify.success({
        title: "Topic added",
        message: `"${created.topic_name}" was saved.`,
      });
      setTopicName("");
      setCaption("");
      setShortBrief("");
      setSourceLink("");
      await loadOwnTopics();
    } catch (err) {
      notify.error({
        title: "Could not add topic",
        message: err instanceof ApiError ? err.message : "Failed to submit topic.",
      });
    } finally {
      setSubmittingTopic(false);
    }
  }

  // Newest first, then filtered client-side by name and caption.
  const sortedOwnTopics = useMemo(
    () =>
      [...ownTopics].sort(
        (a, b) => (toDate(b.created_at)?.getTime() ?? 0) - (toDate(a.created_at)?.getTime() ?? 0),
      ),
    [ownTopics],
  );
  const query = ownQuery.trim().toLowerCase();
  const visibleOwnTopics = query
    ? sortedOwnTopics.filter(
        (t) => t.topic_name.toLowerCase().includes(query) || t.caption.toLowerCase().includes(query),
      )
    : sortedOwnTopics;

  const generatedAt = result ? formatTime(result.generated_at_utc) : "";
  const topics = result?.topics ?? [];
  const runMode: api.ResearchMode = result?.mode === "improved" ? "improved" : "classic";
  const excludedItems = result?.excluded_items ?? [];
  const judgedOut = result?.judged_out ?? [];
  const outsideWindow = result?.outside_window ?? [];
  const repeats = result?.repeats ?? [];
  const runKey = result ? `${runMode}-${result.generated_at_utc}` : "none";
  const shownTopics = showAllTopics ? topics : topics.slice(0, VISIBLE_TOPICS);
  const warnings = result?.warnings ?? [];
  const showRunSkeleton = runState === "loading" || (running && runState !== "ready");

  const freshness =
    runState === "loading" ? (
      <FreshnessIndicator state="none" loading>
        Researched today at 00:00 IST
      </FreshnessIndicator>
    ) : runState === "ready" && result ? (
      <FreshnessIndicator state="fresh">Researched today at {generatedAt}</FreshnessIndicator>
    ) : (
      <FreshnessIndicator state="none">No run yet today</FreshnessIndicator>
    );

  return (
    <>
      <PageHeader
        icon={IconSparkles}
        eyebrow="Create"
        title="Research Agent"
        description="Find trending, source-grounded topics, or add your own."
        meta={freshness}
        refresh={{ label: "Refresh today's run and your topics", onClick: refreshPage, loading: refreshing }}
      />

      <PageBody>
        <SectionCard
          title="New research run"
          caption="Research runs once a day per industry. Running again reuses today's topics unless you ignore the cache."
          actions={
            <SegmentedControl
              aria-label="Research Agent version"
              value={mode}
              onChange={changeMode}
              data={[
                { value: "classic", label: VERSION_LABELS.classic },
                { value: "improved", label: VERSION_LABELS.improved },
              ]}
            />
          }
        >
          <FilterBand>
            <Select
              label="Industry"
              data={INDUSTRIES}
              value={industry}
              onChange={(v) => v && changeIndustry(v)}
              w={200}
              allowDeselect={false}
              rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
            />
            <NumberInput
              label="Topics to generate"
              min={MIN_TOPICS_PER_RUN}
              max={MAX_TOPICS_PER_RUN}
              clampBehavior="strict"
              allowDecimal={false}
              hideControls
              value={topicsPerRun}
              onChange={setTopicsPerRun}
              rightSection={<span className="ui-field-unit">topics</span>}
              rightSectionWidth={72}
              w={180}
            />
            <Switch
              className="ui-switch-field"
              classNames={{ description: "ui-switch-hint" }}
              label="Ignore today's cached results"
              description="Reads the blog sources again (a minute or two)"
              checked={forceRefresh}
              onChange={(e) => setForceRefresh(e.currentTarget.checked)}
            />
            <FilterBandSpacer />
            <Button
              size="md"
              leftSection={<IconSparkles size={18} stroke={1.75} aria-hidden="true" />}
              onClick={() => handleGenerate()}
              loading={running}
            >
              Generate topics
            </Button>
          </FilterBand>
          <p className="ui-version-hint">{VERSION_HINTS[mode]}</p>

          {running && (
            <Notice tone="info">
              A fresh run can take a few minutes. You can leave this page — you'll get a notification when it's
              done.
            </Notice>
          )}
        </SectionCard>

        {showRunSkeleton ? (
          <>
            <SummaryBannerSkeleton icon={IconNews} eyebrow="Today's run" metricLabels={BANNER_METRICS} />
            <section className="ui-stack-14" aria-busy="true" aria-label="Today's topics (loading)">
              <SectionHeading title="Today's topics" />
              <div className="ui-card-grid">
                {Array.from({ length: VISIBLE_TOPICS }).map((_, i) => (
                  <TopicCardSkeleton key={i} />
                ))}
              </div>
            </section>
          </>
        ) : runState === "error" ? (
          <Notice
            tone="error"
            action={
              <Button
                variant="default"
                leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
                onClick={loadTodaysRun}
              >
                Retry
              </Button>
            }
          >
            Couldn't load today's run.
          </Notice>
        ) : runState === "none" || !result ? (
          <EmptyPanel
            card
            compact
            icon={IconNews}
            title={mode === "improved" ? "No improved run yet today." : "No research run yet today."}
            description={`Generate topics to see today's ${
              mode === "improved" ? "improved-version " : ""
            }topics for ${industry}.`}
            action={
              <Button
                variant="default"
                leftSection={<IconSparkles size={18} stroke={1.75} aria-hidden="true" />}
                onClick={() => handleGenerate()}
                loading={running}
              >
                Generate topics
              </Button>
            }
          />
        ) : (
          <>
            <SummaryBanner
              icon={IconNews}
              eyebrow={`Today's run, ${VERSION_LABELS[runMode].toLowerCase()}`}
              title={`${topics.length} ${topics.length === 1 ? "topic" : "topics"} for ${result.industry || industry}`}
              caption={runMode === "improved" ? "Ranked by score, equal scores kept" : "Ranked by relevance to your sources"}
              metrics={[
                { label: "Status", value: <StatusChip kind="run" value={result.status} /> },
                { label: "Source", value: result.from_cache ? "From cache" : "Fresh run" },
                { label: "Articles read", value: result.candidate_count },
                { label: "Generated", value: generatedAt },
              ]}
              action={
                <Button
                  component={Link}
                  to="/topics"
                  variant="default"
                  size="md"
                  rightSection={<IconArrowRight size={16} stroke={1.75} aria-hidden="true" />}
                >
                  Open in Topics
                </Button>
              }
            />

            {/* Keyed by the run, so the lists start closed again when another run is shown. */}
            <ListNotice
              key={`warnings-${runKey}`}
              tone="warning"
              label={`${warnings.length} ${warnings.length === 1 ? "warning" : "warnings"}`}
              items={warnings.map((w, i) => ({ key: `${i}`, content: w }))}
            />

            <ListNotice
              key={`excluded-${runKey}`}
              tone="info"
              label={`${excludedItems.length} ${excludedItems.length === 1 ? "article" : "articles"} left out by the Marketing rules`}
              items={excludedItems.map((x) => ({
                key: x.url,
                content: <LeftOutLine title={x.title} url={x.url} reason={x.reason} />,
              }))}
            />

            <ListNotice
              key={`judged-${runKey}`}
              tone="info"
              label={`${judgedOut.length} ${judgedOut.length === 1 ? "topic" : "topics"} left out by the scope judge`}
              items={judgedOut.map((x, i) => ({
                key: `${i}-${x.url}`,
                content: <LeftOutLine title={x.title} url={x.url} reason={x.reason} />,
              }))}
            />

            <ListNotice
              key={`window-${runKey}`}
              tone="info"
              label={`${outsideWindow.length} ${outsideWindow.length === 1 ? "topic" : "topics"} left out as too old for their update window`}
              items={outsideWindow.map((x, i) => ({
                key: `${i}-${x.url}`,
                content: <LeftOutLine title={x.title} url={x.url} reason={x.reason} />,
              }))}
            />

            <ListNotice
              key={`repeats-${runKey}`}
              tone="info"
              label={`${repeats.length} ${repeats.length === 1 ? "topic" : "topics"} left out as repeats of topics already made`}
              items={repeats.map((x, i) => ({
                key: `${i}-${x.url}`,
                content: <LeftOutLine title={x.title} url={x.url} reason={x.reason} />,
              }))}
            />

            {result.log_file && (
              <p className="ui-version-hint ui-run-log">
                The full process log of this run is saved in <code>{result.log_file}</code>.
              </p>
            )}

            <section className="ui-stack-14" aria-labelledby="todays-topics">
              <SectionHeading
                id="todays-topics"
                title="Today's topics"
                count={topics.length}
                aside="Select topics on the Topics page to send them to the Content Agent"
              />
              {topics.length === 0 ? (
                <EmptyPanel
                  card
                  compact
                  icon={IconMoodEmpty}
                  title="No topics came back from this run."
                  description="Run again and read the blog sources afresh to look for new topics."
                  action={
                    <Button
                      variant="default"
                      leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
                      onClick={() => handleGenerate(true)}
                      loading={running}
                    >
                      Run again
                    </Button>
                  }
                />
              ) : (
                <>
                  <div className="ui-card-grid">
                    {shownTopics.map((t, i) => (
                      <TopicCard
                        key={`${t.rank ?? "x"}-${i}`}
                        rank={t.rank ?? i + 1}
                        sourceType={t.source_type}
                        score={t.score}
                        title={t.topic_name}
                        caption={t.caption}
                        link={t.source_link}
                        dateLabel="Today"
                        pillar={t.pillar}
                        updateType={t.update_type}
                        updateReason={t.update_reason}
                        reviewReason={t.needs_review ? (t.review_reason ?? "Borderline topic") : null}
                        sources={t.sources}
                      />
                    ))}
                  </div>
                  {topics.length > VISIBLE_TOPICS && (
                    <div className="ui-center-row">
                      <Button
                        variant="subtle"
                        aria-expanded={showAllTopics}
                        rightSection={
                          showAllTopics ? (
                            <IconChevronUp size={16} stroke={1.75} aria-hidden="true" />
                          ) : (
                            <IconChevronDown size={16} stroke={1.75} aria-hidden="true" />
                          )
                        }
                        onClick={() => setShowAllTopics((v) => !v)}
                      >
                        {showAllTopics ? "Show fewer" : `Show all ${topics.length} topics`}
                      </Button>
                    </div>
                  )}
                </>
              )}
            </section>
          </>
        )}

        <div className="ui-split">
          <SectionCard title="Add your own topic" caption={`Saved for ${industry} and listed with the Research Agent's topics.`}>
            <form onSubmit={handleSubmitOwnTopic}>
              <div className="ui-form-grid">
                <TextInput
                  label="Topic name"
                  placeholder="e.g. AI adoption in retail banking"
                  required
                  value={topicName}
                  onChange={(e) => setTopicName(e.currentTarget.value)}
                />
                <TextInput
                  label={
                    <>
                      Source link<span className="ui-label-optional">optional</span>
                    </>
                  }
                  placeholder="https://"
                  value={sourceLink}
                  onChange={(e) => setSourceLink(e.currentTarget.value)}
                />
                <div className="ui-counted">
                  <Textarea
                    label="Caption"
                    placeholder="The one-line hook for the post"
                    rows={3}
                    value={caption}
                    onChange={(e) => setCaption(e.currentTarget.value)}
                    required
                  />
                  <span className="ui-field-count" aria-hidden="true">
                    {caption.length}
                  </span>
                </div>
                <div className="ui-counted">
                  <Textarea
                    label="Short brief"
                    placeholder="What the post should cover"
                    rows={3}
                    value={shortBrief}
                    onChange={(e) => setShortBrief(e.currentTarget.value)}
                    required
                  />
                  <span className="ui-field-count" aria-hidden="true">
                    {shortBrief.length}
                  </span>
                </div>
              </div>
              <div className="ui-form-footer">
                <p className="ui-form-note">
                  Fields marked <span className="ui-field-required">*</span> are required.
                </p>
                <Button
                  type="submit"
                  size="md"
                  loading={submittingTopic}
                  leftSection={<IconPencilPlus size={18} stroke={1.75} aria-hidden="true" />}
                >
                  Add topic
                </Button>
              </div>
            </form>
          </SectionCard>

          <SectionCard
            title="Your submitted topics"
            count={ownState === "ready" ? ownTopics.length : undefined}
            caption="Topics you added by hand, newest first."
            busy={ownState === "loading"}
            actions={<SearchField value={ownQuery} onChange={setOwnQuery} placeholder="Search topics" />}
          >
            {ownState === "loading" ? (
              <ListBox label="Your submitted topics (loading)" busy>
                {Array.from({ length: 3 }).map((_, i) => (
                  <ListBoxRowSkeleton key={i} />
                ))}
              </ListBox>
            ) : ownState === "error" ? (
              <Notice
                tone="error"
                action={
                  <Button
                    variant="default"
                    leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
                    onClick={retryOwnTopics}
                  >
                    Retry
                  </Button>
                }
              >
                Couldn't load your topics.
              </Notice>
            ) : ownTopics.length === 0 ? (
              <EmptyPanel compact icon={IconPencilPlus} title="You haven't added any topics yet." />
            ) : visibleOwnTopics.length === 0 ? (
              <EmptyPanel compact icon={IconSearch} title={`No submitted topics match "${ownQuery.trim()}".`} />
            ) : (
              <ListBox label="Your submitted topics">
                {visibleOwnTopics.map((t) => (
                  <ListBoxRow
                    key={t.id}
                    title={t.topic_name}
                    caption={t.caption}
                    author={t.author_name}
                    date={formatDate(t.created_at, "")}
                    link={t.source_link}
                  />
                ))}
              </ListBox>
            )}
          </SectionCard>
        </div>
      </PageBody>
    </>
  );
}
