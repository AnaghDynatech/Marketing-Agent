import { useEffect, useState, type FormEvent } from "react";
import {
  Title,
  Text,
  Paper,
  Select,
  TextInput,
  Textarea,
  Button,
  Group,
  Stack,
  SimpleGrid,
  Card,
  Badge,
  Box,
  Image,
  ActionIcon,
  Tooltip,
  Popover,
  Alert,
  Skeleton,
  ThemeIcon,
  FileButton,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconUpload, IconFile, IconTrash, IconInfoCircle, IconPhotoOff } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { AUTO_COMPOSITABLE_COLOR, NOT_AUTO_COMPOSITABLE_COLOR } from "../lib/statusColors";

const FALLBACK_TYPES = ["logo", "badge", "icon", "background", "font", "voice_guide", "other"];
const FALLBACK_NAMING_GUIDANCE =
  'Use a short, specific name the Visual Agent can recognize later - e.g. "Microsoft Solutions Partner Badge", ' +
  'not "badge1" or "final_v2". In the description, say when it should be used.';

const PREVIEWABLE_EXTENSIONS = new Set(["png", "jpg", "jpeg", "webp", "gif", "bmp", "svg"]);

export default function Assets() {
  const { token } = useAuth();
  const [assets, setAssets] = useState<api.AssetItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [suggestedTypes, setSuggestedTypes] = useState<string[]>(FALLBACK_TYPES);
  const [namingGuidance, setNamingGuidance] = useState(FALLBACK_NAMING_GUIDANCE);

  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [assetType, setAssetType] = useState<string | null>("badge");
  const [customType, setCustomType] = useState("");
  const [description, setDescription] = useState("");
  const [uploading, setUploading] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);

  function refresh() {
    setLoading(true);
    api
      .listAssets()
      .then(setAssets)
      .catch((err) => {
        notifications.show({
          title: "Could not load assets",
          message: err instanceof ApiError ? err.message : "Failed to load assets.",
          color: "red",
        });
      })
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    refresh();
    api
      .getAssetsConfig()
      .then((cfg) => {
        setSuggestedTypes(cfg.suggested_asset_types);
        setNamingGuidance(cfg.naming_guidance);
      })
      .catch(() => {
        setSuggestedTypes(FALLBACK_TYPES);
        setNamingGuidance(FALLBACK_NAMING_GUIDANCE);
      });
  }, []);

  async function handleUpload(e: FormEvent) {
    e.preventDefault();
    if (!token || !file) {
      notifications.show({ title: "No file selected", message: "Please choose a file to upload.", color: "yellow" });
      return;
    }
    const finalType = assetType === "other" ? customType.trim() : assetType ?? "";
    if (name.trim().length < 3) {
      notifications.show({
        title: "Name too short",
        message: "Give this asset a short, specific name (at least 3 characters) - see the guidance above.",
        color: "yellow",
      });
      return;
    }
    if (!finalType) {
      notifications.show({ title: "Type required", message: "Choose or enter an asset type.", color: "yellow" });
      return;
    }
    if (!description.trim()) {
      notifications.show({
        title: "Description required",
        message: "Say when this asset should be used - see the guidance above.",
        color: "yellow",
      });
      return;
    }

    setUploading(true);
    try {
      await api.uploadAsset(token, file, name.trim(), finalType, description.trim());
      notifications.show({ title: "Asset uploaded", message: name.trim(), color: "green" });
      setFile(null);
      setName("");
      setDescription("");
      refresh();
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

  async function handleDelete(id: number) {
    if (!token) return;
    setDeletingId(id);
    try {
      await api.deleteAsset(token, id);
      notifications.show({ title: "Asset deleted", message: "Removed from the brand asset library.", color: "gray" });
      setConfirmDeleteId(null);
      refresh();
    } catch (err) {
      notifications.show({
        title: "Could not delete this asset",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <Stack gap="lg" maw={1200} mx="auto">
      <div>
        <Title order={2}>Brand Assets</Title>
        <Text size="sm" c="dimmed">
          Logos, badges, icons, fonts - anything the Visual Agent should know about. Every file here is stored and
          used exactly as uploaded: no AI model ever redraws or alters a single pixel of it, only the generated
          background image is composited around it by plain code.
        </Text>
      </div>

      <Paper withBorder radius="md" p="lg">
        <Title order={4} mb="md">
          Upload an asset
        </Title>
        <Alert icon={<IconInfoCircle size={16} />} color="violet" variant="light" mb="md">
          {namingGuidance}
        </Alert>
        <form onSubmit={handleUpload}>
          <Stack maw={480}>
            <Box>
              <Text size="sm" fw={500} mb={4}>
                File
              </Text>
              <FileButton onChange={setFile} accept="image/*,.svg,.ttf,.otf,.woff,.woff2,.pdf">
                {(props) => (
                  <Button {...props} variant="light" leftSection={<IconUpload size={16} />}>
                    {file ? file.name : "Choose file (image, SVG, font, or PDF brand guide)"}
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
              label="Name"
              description="Short and specific - this is what the Visual Agent matches against a post's topic"
              placeholder='e.g. "Microsoft Solutions Partner Badge"'
              value={name}
              onChange={(e) => setName(e.currentTarget.value)}
              required
            />

            <Select
              label="Type"
              data={suggestedTypes}
              value={assetType}
              onChange={setAssetType}
              allowDeselect={false}
            />
            {assetType === "other" && (
              <TextInput
                label="Custom type name"
                value={customType}
                onChange={(e) => setCustomType(e.currentTarget.value)}
              />
            )}

            <Textarea
              label="Description / usage note"
              description='Say when this should be used, e.g. "only for posts about Microsoft partnership or certifications"'
              autosize
              minRows={2}
              value={description}
              onChange={(e) => setDescription(e.currentTarget.value)}
              required
            />

            <Button type="submit" loading={uploading} w="fit-content" leftSection={<IconUpload size={16} />}>
              Upload
            </Button>
          </Stack>
        </form>
      </Paper>

      <Paper withBorder radius="md" p="lg">
        <Title order={4} mb="md">
          Library
        </Title>
        {loading ? (
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="md">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} height={180} radius="md" />
            ))}
          </SimpleGrid>
        ) : !assets || assets.length === 0 ? (
          <Group c="dimmed" gap="xs">
            <ThemeIcon variant="light" color="gray" size={24}>
              <IconPhotoOff size={14} />
            </ThemeIcon>
            <Text size="sm">No assets uploaded yet.</Text>
          </Group>
        ) : (
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="md">
            {assets.map((a) => (
              <Card key={a.id} withBorder radius="md" padding="sm">
                <Card.Section>
                  <Box
                    style={{
                      height: 120,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      background: "var(--mantine-color-gray-light)",
                    }}
                  >
                    {PREVIEWABLE_EXTENSIONS.has(a.file_extension) ? (
                      <Image src={api.imageUrl(a.file_url)} alt={a.name} fit="contain" h={110} w="auto" />
                    ) : (
                      <Stack align="center" gap={4}>
                        <IconFile size={28} />
                        <Text size="xs" c="dimmed">
                          .{a.file_extension || "file"}
                        </Text>
                      </Stack>
                    )}
                  </Box>
                </Card.Section>

                <Stack gap={4} mt="sm">
                  <Group justify="space-between" wrap="nowrap">
                    <Text size="sm" fw={600} lineClamp={1}>
                      {a.name}
                    </Text>
                    <Popover
                      opened={confirmDeleteId === a.id}
                      onChange={(open) => setConfirmDeleteId(open ? a.id : null)}
                      withArrow
                      position="bottom-end"
                    >
                      <Popover.Target>
                        <Tooltip label="Delete">
                          <ActionIcon
                            size="sm"
                            variant="subtle"
                            color="red"
                            loading={deletingId === a.id}
                            onClick={() => setConfirmDeleteId(a.id)}
                            aria-label="Delete asset"
                          >
                            <IconTrash size={14} />
                          </ActionIcon>
                        </Tooltip>
                      </Popover.Target>
                      <Popover.Dropdown maw={220}>
                        <Text size="sm" mb={8}>
                          Delete "{a.name}"? This can't be undone.
                        </Text>
                        <Group gap={6} justify="flex-end">
                          <Button size="xs" variant="default" onClick={() => setConfirmDeleteId(null)}>
                            Cancel
                          </Button>
                          <Button size="xs" color="red" onClick={() => handleDelete(a.id)}>
                            Delete
                          </Button>
                        </Group>
                      </Popover.Dropdown>
                    </Popover>
                  </Group>

                  <Group gap={4}>
                    <Badge size="xs" variant="light" color="violet">
                      {a.asset_type}
                    </Badge>
                    {a.is_auto_compositable ? (
                      <Tooltip label="A raster image - the Visual Agent can automatically paste it onto a generated image when the post's topic matches this asset's name/description">
                        <Badge size="xs" variant="outline" color={AUTO_COMPOSITABLE_COLOR}>
                          Eligible for auto-placement
                        </Badge>
                      </Tooltip>
                    ) : (
                      <Tooltip label="This file type (SVG, font, PDF, etc.) can't be pasted onto a generated image automatically - kept here for reference/manual use only">
                        <Badge size="xs" variant="outline" color={NOT_AUTO_COMPOSITABLE_COLOR}>
                          Reference only
                        </Badge>
                      </Tooltip>
                    )}
                  </Group>

                  {a.description && (
                    <Text size="xs" c="dimmed" lineClamp={2}>
                      {a.description}
                    </Text>
                  )}
                </Stack>
              </Card>
            ))}
          </SimpleGrid>
        )}
      </Paper>
    </Stack>
  );
}
