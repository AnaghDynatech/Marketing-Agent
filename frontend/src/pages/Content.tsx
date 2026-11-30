import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Title,
  Text,
  Paper,
  SegmentedControl,
  Group,
  Stack,
  SimpleGrid,
  Card,
  Badge,
  Skeleton,
  ThemeIcon,
  Button,
  ActionIcon,
  Tooltip,
  Popover,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconMoodEmpty, IconBrandLinkedin, IconSparkles, IconTrash } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";

const STATUS_FILTERS = [
  { label: "All", value: "" },
  { label: "Awaiting approval", value: "Awaiting approval" },
  { label: "Approved", value: "Approved" },
];

const STATUS_COLOR: Record<string, string> = {
  Drafting: "gray",
  "Awaiting approval": "yellow",
  Approved: "green",
};

const PLATFORM_ICON: Record<string, typeof IconBrandLinkedin> = {
  LinkedIn: IconBrandLinkedin,
};

export default function Content() {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [statusFilter, setStatusFilter] = useState("");
  const [posts, setPosts] = useState<api.ContentPostSummary[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [deletingPostId, setDeletingPostId] = useState<number | null>(null);

  function refresh() {
    setLoading(true);
    api
      .listContentPosts({ industry: "IT" })
      .then(setPosts)
      .catch((err) => {
        notifications.show({
          title: "Could not load content",
          message: err instanceof ApiError ? err.message : "Failed to load posts.",
          color: "red",
        });
      })
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    refresh();
  }, []);

  async function handleDeletePost(postId: number) {
    if (!token) return;
    try {
      await api.deleteContentPost(token, postId);
      notifications.show({ title: "Post deleted", message: "All its versions were removed.", color: "gray" });
      setDeletingPostId(null);
      refresh();
    } catch (err) {
      notifications.show({
        title: "Could not delete this post",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    }
  }

  const filteredPosts = posts?.filter((p) => !statusFilter || p.status === statusFilter) ?? [];

  return (
    <Stack gap="lg" maw={1200} mx="auto">
      <div>
        <Title order={2}>Content</Title>
        <Text size="sm">
          Posts the Content Agent has drafted from your chosen topics - review the versions and pick
          one per platform.
        </Text>
      </div>

      <Paper withBorder radius="md" p="lg">
        <SegmentedControl value={statusFilter} onChange={setStatusFilter} data={STATUS_FILTERS} />
      </Paper>

      {loading ? (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} height={150} radius="md" />
          ))}
        </SimpleGrid>
      ) : filteredPosts.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Stack align="center" gap="xs">
            <ThemeIcon variant="light" color="gray" size={40} radius="xl">
              <IconMoodEmpty size={22} />
            </ThemeIcon>
            <Text>No posts yet.</Text>
            <Text size="xs">Select topics on the Topics page and send them to the Content Agent.</Text>
          </Stack>
        </Paper>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
          {filteredPosts.map((post) => (
            <Card key={post.id} withBorder radius="md" padding="lg">
              <Group justify="space-between" mb="xs">
                <Badge color={STATUS_COLOR[post.status] ?? "gray"} variant="light" size="sm">
                  {post.status}
                </Badge>
                <Group gap={6}>
                  <Text size="xs">
                    {post.created_at ? new Date(post.created_at).toLocaleDateString() : ""}
                  </Text>
                  <Popover
                    opened={deletingPostId === post.id}
                    onChange={(open) => setDeletingPostId(open ? post.id : null)}
                    withArrow
                    position="bottom-end"
                  >
                    <Popover.Target>
                      <Tooltip label="Delete this post">
                        <ActionIcon
                          size="sm"
                          variant="subtle"
                          color="red"
                          aria-label="Delete post"
                          onClick={() => setDeletingPostId(post.id)}
                        >
                          <IconTrash size={14} />
                        </ActionIcon>
                      </Tooltip>
                    </Popover.Target>
                    <Popover.Dropdown>
                      <Text size="sm" mb={8}>
                        Delete this post and all its versions? This can't be undone.
                      </Text>
                      <Group gap={6} justify="flex-end">
                        <Button size="xs" variant="default" onClick={() => setDeletingPostId(null)}>
                          Cancel
                        </Button>
                        <Button size="xs" color="red" onClick={() => handleDeletePost(post.id)}>
                          Delete
                        </Button>
                      </Group>
                    </Popover.Dropdown>
                  </Popover>
                </Group>
              </Group>
              <Text fw={600} size="sm" lineClamp={2} mb="sm">
                {post.topic_name ?? "(topic removed)"}
              </Text>
              <Group gap={6} mb="md">
                {post.platforms.map((pp) => {
                  const Icon = PLATFORM_ICON[pp.platform] ?? IconSparkles;
                  return (
                    <Badge
                      key={pp.platform}
                      variant="outline"
                      color={STATUS_COLOR[pp.status] ?? "gray"}
                      size="sm"
                      leftSection={<Icon size={12} />}
                    >
                      {pp.platform}
                    </Badge>
                  );
                })}
              </Group>
              <Button fullWidth variant="light" onClick={() => navigate(`/content/posts/${post.id}`)}>
                Review versions
              </Button>
            </Card>
          ))}
        </SimpleGrid>
      )}
    </Stack>
  );
}
