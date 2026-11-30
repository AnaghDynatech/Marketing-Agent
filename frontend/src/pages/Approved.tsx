import { useEffect, useMemo, useState } from "react";
import {
  Title,
  Text,
  Paper,
  Group,
  Stack,
  SimpleGrid,
  Card,
  Badge,
  Skeleton,
  ThemeIcon,
  Box,
  CopyButton,
  ActionIcon,
  Tooltip,
  Divider,
  TextInput,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import {
  IconMoodEmpty,
  IconBrandLinkedin,
  IconCheck,
  IconCopy,
  IconSparkles,
  IconUserCircle,
  IconSearch,
  IconX,
} from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import ImageLightbox from "../components/ImageLightbox";

const PLATFORM_ICON: Record<string, typeof IconBrandLinkedin> = {
  LinkedIn: IconBrandLinkedin,
};

export default function Approved() {
  const [items, setItems] = useState<api.SelectedContentItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [lightboxImage, setLightboxImage] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  useEffect(() => {
    api
      .listSelectedContent("IT")
      .then(setItems)
      .catch((err) => {
        notifications.show({
          title: "Could not load approved content",
          message: err instanceof ApiError ? err.message : "Failed to load.",
          color: "red",
        });
      })
      .finally(() => setLoading(false));
  }, []);

  const filteredItems = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return items ?? [];
    return (items ?? []).filter((item) => (item.topic_name ?? "").toLowerCase().includes(query));
  }, [items, search]);

  return (
    <Stack gap="lg" maw={1200} mx="auto">
      <div>
        <Title order={2}>Approved Content</Title>
        <Text size="sm">
          Every post with a version you've chosen - the final text and image together, in one
          place, ready for posting.
        </Text>
      </div>

      {!loading && items && items.length > 0 && (
        <Paper withBorder radius="md" p="lg">
          <TextInput
            label="Search by topic"
            placeholder="Topic name..."
            leftSection={<IconSearch size={16} />}
            rightSection={
              search ? (
                <ActionIcon variant="subtle" color="gray" onClick={() => setSearch("")} aria-label="Clear search">
                  <IconX size={14} />
                </ActionIcon>
              ) : null
            }
            value={search}
            onChange={(e) => setSearch(e.currentTarget.value)}
            maw={360}
          />
        </Paper>
      )}

      {loading ? (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} height={320} radius="md" />
          ))}
        </SimpleGrid>
      ) : !items || items.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Stack align="center" gap="xs">
            <ThemeIcon variant="light" color="gray" size={40} radius="xl">
              <IconMoodEmpty size={22} />
            </ThemeIcon>
            <Text>Nothing approved yet.</Text>
            <Text size="xs">Choose a version on the Content page and it will show up here.</Text>
          </Stack>
        </Paper>
      ) : filteredItems.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Stack align="center" gap="xs">
            <ThemeIcon variant="light" color="gray" size={40} radius="xl">
              <IconMoodEmpty size={22} />
            </ThemeIcon>
            <Text>No approved content matches "{search}".</Text>
          </Stack>
        </Paper>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {filteredItems.map((item) => {
            const Icon = PLATFORM_ICON[item.platform ?? ""] ?? IconSparkles;
            return (
              <Card key={item.id} withBorder radius="md" padding={0} style={{ overflow: "hidden" }}>
                {item.image_url ? (
                  <Box
                    h={200}
                    style={{ cursor: "zoom-in", backgroundColor: "var(--mantine-color-dark-6)" }}
                    onClick={() => setLightboxImage(api.imageUrl(item.image_url!))}
                  >
                    <img
                      src={api.imageUrl(item.image_url)}
                      alt={item.image_text}
                      style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
                    />
                  </Box>
                ) : (
                  <Box
                    h={200}
                    style={{
                      background: "linear-gradient(135deg, var(--mantine-color-violet-7), var(--mantine-color-grape-6))",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      padding: 12,
                    }}
                  >
                    <Text ta="center" fw={700} c="white" size="sm">
                      {item.image_text}
                    </Text>
                  </Box>
                )}

                <Box p="md">
                  <Group justify="space-between" mb="xs">
                    <Badge variant="light" color="green" size="sm" leftSection={<Icon size={12} />}>
                      {item.platform}
                    </Badge>
                    <Badge variant="filled" color="violet" size="md">
                      Version {item.version_number}
                    </Badge>
                  </Group>

                  <Text fw={800} size="md" lineClamp={2} mb={6}>
                    {item.topic_name ?? "(topic removed)"}
                  </Text>

                  <Text size="sm" lineClamp={4} style={{ whiteSpace: "pre-wrap" }}>
                    {item.caption}
                  </Text>

                  <Group gap={4} mt={8} wrap="wrap">
                    {item.hashtags.map((tag) => (
                      <Text key={tag} size="xs" c="blue" fw={500}>
                        {tag}
                      </Text>
                    ))}
                  </Group>

                  <Divider my="sm" />

                  <Group justify="space-between">
                    <Group gap={6}>
                      <IconUserCircle size={14} />
                      <Text size="xs">
                        {item.chosen_by ?? "unknown"}
                        {item.chosen_at ? ` · ${new Date(item.chosen_at).toLocaleDateString()}` : ""}
                      </Text>
                    </Group>
                    <CopyButton value={item.caption} timeout={1500}>
                      {({ copied, copy }) => (
                        <Tooltip label={copied ? "Copied" : "Copy caption"}>
                          <ActionIcon
                            size="sm"
                            variant="subtle"
                            color={copied ? "green" : "gray"}
                            onClick={copy}
                            aria-label="Copy caption"
                          >
                            {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
                          </ActionIcon>
                        </Tooltip>
                      )}
                    </CopyButton>
                  </Group>
                </Box>
              </Card>
            );
          })}
        </SimpleGrid>
      )}

      <ImageLightbox src={lightboxImage} onClose={() => setLightboxImage(null)} />
    </Stack>
  );
}
