import { useEffect, useState, type FormEvent } from "react";
import {
  Title,
  Text,
  Paper,
  Select,
  Button,
  Group,
  Stack,
  Table,
  TextInput,
  FileButton,
  Badge,
  Anchor,
  ThemeIcon,
  Skeleton,
  Box,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconUpload, IconFile, IconDatabase } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";

const INDUSTRIES = ["IT"];

export default function Sources() {
  const { token } = useAuth();
  const [industry, setIndustry] = useState(INDUSTRIES[0]);
  const [sources, setSources] = useState<api.Source[]>([]);
  const [loading, setLoading] = useState(true);

  const [file, setFile] = useState<File | null>(null);
  const [category, setCategory] = useState("");
  const [note, setNote] = useState("");
  const [uploading, setUploading] = useState(false);

  async function refresh() {
    setLoading(true);
    try {
      const list = await api.listSources(industry);
      setSources(list);
    } catch (err) {
      notifications.show({
        title: "Could not load sources",
        message: err instanceof ApiError ? err.message : "Failed to load sources.",
        color: "red",
      });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [industry]);

  async function handleUpload(e: FormEvent) {
    e.preventDefault();
    if (!token || !file) {
      notifications.show({
        title: "No file selected",
        message: "Please choose a file to upload.",
        color: "yellow",
      });
      return;
    }
    if (!category.trim()) {
      notifications.show({
        title: "Category required",
        message: "Please enter a category for this source.",
        color: "yellow",
      });
      return;
    }
    setUploading(true);
    try {
      await api.uploadSource(token, industry, file, category.trim(), note || undefined);
      notifications.show({
        title: "Source uploaded",
        message: file.name,
        color: "green",
      });
      setFile(null);
      setCategory("");
      setNote("");
      await refresh();
    } catch (err) {
      notifications.show({
        title: "Upload failed",
        message: err instanceof ApiError ? err.message : "Upload failed.",
        color: "red",
      });
    } finally {
      setUploading(false);
    }
  }

  return (
    <Stack gap="lg" maw={1200} mx="auto">
      <div>
        <Title order={2}>Sources</Title>
        <Text c="dimmed" size="sm">
          Fixed sources the Research Agent draws topics from, plus anything you upload.
        </Text>
      </div>

      <Paper withBorder radius="md" p="lg">
        <Group justify="space-between" mb="md">
          <Select
            label="Industry"
            data={INDUSTRIES}
            value={industry}
            onChange={(v) => v && setIndustry(v)}
            w={160}
            allowDeselect={false}
          />
        </Group>

        {loading ? (
          <Stack>
            <Skeleton height={28} />
            <Skeleton height={28} />
            <Skeleton height={28} />
          </Stack>
        ) : sources.length === 0 ? (
          <Group c="dimmed" gap="xs">
            <ThemeIcon variant="light" color="gray" size={24}>
              <IconDatabase size={14} />
            </ThemeIcon>
            <Text size="sm">No sources yet for this industry.</Text>
          </Group>
        ) : (
          <Table.ScrollContainer minWidth={600}>
            <Table verticalSpacing="sm" highlightOnHover>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Type</Table.Th>
                  <Table.Th>Category</Table.Th>
                  <Table.Th>Name / URL</Table.Th>
                  <Table.Th>Added</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {sources.map((s) => (
                  <Table.Tr key={s.id}>
                    <Table.Td>
                      <Badge variant="light" color="violet" size="sm">
                        {s.source_type}
                      </Badge>
                    </Table.Td>
                    <Table.Td>{s.category}</Table.Td>
                    <Table.Td>
                      {s.original_filename ?? (
                        <Anchor href={s.url} target="_blank" rel="noreferrer" size="sm">
                          {s.url}
                        </Anchor>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm" c="dimmed" className="ui-tabular">
                        {s.created_at ? new Date(s.created_at).toLocaleDateString() : "-"}
                      </Text>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
      </Paper>

      <Paper withBorder radius="md" p="lg">
        <Title order={4} mb="md">
          Upload a Source
        </Title>
        <form onSubmit={handleUpload}>
          <Stack maw={480}>
            <Box>
              <Text size="sm" fw={500} mb={4}>
                File
              </Text>
              <FileButton onChange={setFile} accept=".pdf,.xlsx,.xls,.docx,.doc,.txt,.csv">
                {(props) => (
                  <Button {...props} variant="light" leftSection={<IconUpload size={16} />}>
                    {file ? file.name : "Choose file (PDF, Excel, Word, or text)"}
                  </Button>
                )}
              </FileButton>
              {file && (
                <Group gap={4} mt={6} c="dimmed">
                  <IconFile size={14} />
                  <Text size="xs">{file.name}</Text>
                </Group>
              )}
            </Box>
            <TextInput
              label="Category"
              value={category}
              onChange={(e) => setCategory(e.currentTarget.value)}
              required
            />
            <TextInput
              label="Note"
              description="Optional"
              value={note}
              onChange={(e) => setNote(e.currentTarget.value)}
            />
            <Button type="submit" loading={uploading} w="fit-content">
              Upload
            </Button>
          </Stack>
        </form>
      </Paper>
    </Stack>
  );
}
