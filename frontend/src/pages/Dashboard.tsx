import { useEffect, useState, type FormEvent } from "react";
import {
  Title,
  Text,
  Paper,
  Select,
  NumberInput,
  Switch,
  Button,
  Group,
  Stack,
  SimpleGrid,
  Card,
  Badge,
  Accordion,
  Alert,
  TextInput,
  Textarea,
  Divider,
  ThemeIcon,
  Anchor,
  Skeleton,
  Box,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconSparkles,
  IconAlertTriangle,
  IconExternalLink,
  IconDatabase,
  IconWorld,
  IconPencilPlus,
  IconUserCircle,
} from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { RESEARCH_RUN_STATUS_COLOR } from "../lib/statusColors";

const INDUSTRIES = ["IT"];
const MIN_TOPICS_PER_RUN = 1;
const MAX_TOPICS_PER_RUN = 10;

const SOURCE_ICON: Record<string, typeof IconDatabase> = {
  own_topic: IconUserCircle,
};

export default function Dashboard() {
  const { token } = useAuth();

  const [industry, setIndustry] = useState(INDUSTRIES[0]);
  const [topicsPerRun, setTopicsPerRun] = useState<number | string>(10);
  const [forceRefresh, setForceRefresh] = useState(false);

  const [result, setResult] = useState<api.ResearchRunResult | null>(null);
  const [ownTopics, setOwnTopics] = useState<api.OwnTopic[]>([]);
  const [running, setRunning] = useState(false);

  const [topicName, setTopicName] = useState("");
  const [caption, setCaption] = useState("");
  const [shortBrief, setShortBrief] = useState("");
  const [sourceLink, setSourceLink] = useState("");
  const [submittingTopic, setSubmittingTopic] = useState(false);

  useEffect(() => {
    api.listOwnTopics(industry).then(setOwnTopics).catch(() => setOwnTopics([]));
  }, [industry]);

  // Fires the request and leaves it running in the background - the page
  // stays usable (and you can navigate away entirely) while a persistent
  // toast tracks progress, same pattern as content/image generation.
  async function handleGenerate() {
    if (!token) return;
    const requestedCount = Math.max(
      MIN_TOPICS_PER_RUN,
      Math.min(MAX_TOPICS_PER_RUN, Number(topicsPerRun) || MIN_TOPICS_PER_RUN),
    );
    setRunning(true);

    const notifId = `research-run-${Date.now()}`;
    notifications.show({
      id: notifId,
      title: "Generating topics...",
      message: "This can take a few minutes (web search + transcript fetching). Feel free to keep working.",
      loading: true,
      autoClose: false,
      withCloseButton: false,
    });

    try {
      const run = await api.triggerResearch(token, industry, requestedCount, forceRefresh);
      setResult(run);
      notifications.update({
        id: notifId,
        loading: false,
        autoClose: 6000,
        color: RESEARCH_RUN_STATUS_COLOR[run.status] ?? "violet",
        title: "Topics generated",
        message: `${run.topics.length} topics ready (${run.status}, ${
          run.from_cache ? "from cache" : "freshly generated"
        })`,
      });
    } catch (err) {
      notifications.update({
        id: notifId,
        loading: false,
        autoClose: false,
        color: "red",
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
      notifications.show({
        title: "Caption and short brief required",
        message: "Please fill in both the caption and the short brief.",
        color: "yellow",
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
      notifications.show({
        title: "Topic added",
        message: `"${created.topic_name}" was saved.`,
        color: "green",
      });
      setTopicName("");
      setCaption("");
      setShortBrief("");
      setSourceLink("");
      const refreshed = await api.listOwnTopics(industry);
      setOwnTopics(refreshed);
    } catch (err) {
      notifications.show({
        title: "Could not add topic",
        message: err instanceof ApiError ? err.message : "Failed to submit topic.",
        color: "red",
      });
    } finally {
      setSubmittingTopic(false);
    }
  }

  return (
    <Stack gap="lg" maw={1200} mx="auto">
      <div>
        <Title order={2}>Research Agent</Title>
        <Text c="dimmed" size="sm">
          Discover trending, source-grounded topics or add your own.
        </Text>
      </div>

      <Paper withBorder radius="md" p="lg">
        <Group align="flex-end" gap="md" wrap="wrap">
          <Select
            label="Industry"
            data={INDUSTRIES}
            value={industry}
            onChange={(v) => v && setIndustry(v)}
            w={160}
            allowDeselect={false}
          />

          <NumberInput
            label="Topics to generate"
            description={`Enter ${MIN_TOPICS_PER_RUN} to ${MAX_TOPICS_PER_RUN}`}
            min={MIN_TOPICS_PER_RUN}
            max={MAX_TOPICS_PER_RUN}
            clampBehavior="strict"
            value={topicsPerRun}
            onChange={setTopicsPerRun}
            w={160}
          />

          <Switch
            label="Force fresh run"
            description="Ignore today's cached results"
            checked={forceRefresh}
            onChange={(e) => setForceRefresh(e.currentTarget.checked)}
          />

          <Button
            leftSection={<IconSparkles size={18} />}
            onClick={handleGenerate}
            loading={running}
          >
            Generate Topics
          </Button>
        </Group>

        {running && (
          <Text size="sm" c="dimmed" mt="md" fs="italic">
            A fresh run can take a few minutes (web search + transcript fetching). Feel free to
            navigate away - a notification will let you know when it's done.
          </Text>
        )}

        {result && (
          <Group mt="md" gap="xs">
            <Badge color={RESEARCH_RUN_STATUS_COLOR[result.status] ?? "gray"} variant="light">
              {result.status}
            </Badge>
            <Badge variant="outline" color="gray" className="ui-tabular">
              {result.topics.length} topics
            </Badge>
            <Badge variant="outline" color="gray">
              {result.from_cache ? "from cache" : "freshly generated"}
            </Badge>
            {result.used_web_search && (
              <Badge variant="outline" color="blue" leftSection={<IconWorld size={12} />}>
                used web search
              </Badge>
            )}
          </Group>
        )}

        {result && result.warnings.length > 0 && (
          <Accordion mt="md" variant="contained">
            <Accordion.Item value="warnings">
              <Accordion.Control icon={<IconAlertTriangle size={16} color="orange" />}>
                <span className="ui-tabular">{result.warnings.length} warning(s)</span>
              </Accordion.Control>
              <Accordion.Panel>
                <Stack gap={4}>
                  {result.warnings.map((w, i) => (
                    <Text key={i} size="sm" c="dimmed">
                      {w}
                    </Text>
                  ))}
                </Stack>
              </Accordion.Panel>
            </Accordion.Item>
          </Accordion>
        )}
      </Paper>

      {running && !result && (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} height={160} radius="md" />
          ))}
        </SimpleGrid>
      )}

      {result && result.topics.length > 0 && (
        <Box>
          <Title order={4} mb="sm">
            Generated Topics
          </Title>
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
            {result.topics.map((t, i) => {
              const Icon = SOURCE_ICON[t.source_type] ?? IconDatabase;
              return (
                <Card key={i} withBorder radius="md" padding="lg">
                  <Group justify="space-between" mb="xs">
                    <Badge color="violet" variant="filled" size="sm" className="ui-tabular">
                      #{t.rank ?? i + 1}
                    </Badge>
                    <Badge
                      variant="light"
                      color="gray"
                      size="sm"
                      leftSection={<Icon size={12} />}
                    >
                      {t.source_type}
                    </Badge>
                  </Group>
                  <Text fw={600} size="md" lineClamp={2}>
                    {t.topic_name}
                  </Text>
                  <Text size="sm" c="dimmed" mt={6} lineClamp={4}>
                    {t.caption}
                  </Text>
                  {t.source_link && (
                    <Anchor
                      href={t.source_link}
                      target="_blank"
                      rel="noreferrer"
                      size="xs"
                      mt="sm"
                      style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
                    >
                      Source <IconExternalLink size={12} />
                    </Anchor>
                  )}
                </Card>
              );
            })}
          </SimpleGrid>
        </Box>
      )}

      <Divider />

      <Paper withBorder radius="md" p="lg">
        <Group mb="md">
          <ThemeIcon variant="light" color="violet" size={32} radius="xl">
            <IconPencilPlus size={18} />
          </ThemeIcon>
          <Title order={4}>Submit Your Own Topic</Title>
        </Group>

        <form onSubmit={handleSubmitOwnTopic}>
          <Stack maw={520}>
            <TextInput
              label="Topic name"
              placeholder="e.g. AI adoption in retail banking"
              required
              value={topicName}
              onChange={(e) => setTopicName(e.currentTarget.value)}
            />
            <Textarea
              label="Caption"
              rows={2}
              value={caption}
              onChange={(e) => setCaption(e.currentTarget.value)}
              required
            />
            <Textarea
              label="Short brief"
              rows={2}
              value={shortBrief}
              onChange={(e) => setShortBrief(e.currentTarget.value)}
              required
            />
            <TextInput
              label="Source link"
              description="Optional"
              value={sourceLink}
              onChange={(e) => setSourceLink(e.currentTarget.value)}
            />
            <Button type="submit" loading={submittingTopic} w="fit-content">
              Add Topic
            </Button>
          </Stack>
        </form>
      </Paper>

      {ownTopics.length > 0 && (
        <Paper withBorder radius="md" p="lg">
          <Title order={4} mb="sm">
            Previously Submitted Own Topics
          </Title>
          <Stack gap="sm">
            {ownTopics.map((t) => (
              <Alert key={t.id} variant="light" color="gray" p="sm">
                <Group justify="space-between">
                  <Text fw={600}>{t.topic_name}</Text>
                  <Badge variant="dot" color="violet" size="sm">
                    {t.author_name ?? "unknown"}
                  </Badge>
                </Group>
                <Text size="sm" c="dimmed" mt={4}>
                  {t.caption}
                </Text>
              </Alert>
            ))}
          </Stack>
        </Paper>
      )}
    </Stack>
  );
}
