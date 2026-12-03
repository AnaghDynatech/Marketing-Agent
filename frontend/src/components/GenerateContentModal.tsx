import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Modal, Stack, Text, Select, NumberInput, Group, Button } from "@mantine/core";
import { IconSparkles } from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";

const PLATFORMS = ["LinkedIn"];
const FALLBACK_MIN_VERSIONS = 1;
const FALLBACK_MAX_VERSIONS = 5;
const FALLBACK_LAYOUTS = ["headline_boxes", "carousel", "one_pager", "event_or_webinar"];
const FALLBACK_LAYOUT_LABELS: Record<string, string> = {
  headline_boxes: "Headline + 3 boxes",
  carousel: "Carousel",
  one_pager: "One-pager",
  event_or_webinar: "Event / webinar",
};

interface Props {
  topicIds: number[];
  opened: boolean;
  onClose: () => void;
  onGenerated: (results: api.GenerateContentResultItem[]) => void;
}

export default function GenerateContentModal({ topicIds, opened, onClose, onGenerated }: Props) {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [platform, setPlatform] = useState(PLATFORMS[0]);
  const [versionCount, setVersionCount] = useState<number | string>(3);
  const [minVersions, setMinVersions] = useState(FALLBACK_MIN_VERSIONS);
  const [maxVersions, setMaxVersions] = useState(FALLBACK_MAX_VERSIONS);
  const [layout, setLayout] = useState("auto");
  const [layouts, setLayouts] = useState(FALLBACK_LAYOUTS);
  const [layoutLabels, setLayoutLabels] = useState(FALLBACK_LAYOUT_LABELS);

  useEffect(() => {
    api
      .getContentConfig()
      .then((cfg) => {
        setMinVersions(cfg.min_versions_per_post);
        setMaxVersions(cfg.max_versions_per_post);
        if (cfg.layouts?.length) setLayouts(cfg.layouts);
        if (cfg.layout_labels) setLayoutLabels(cfg.layout_labels);
      })
      .catch(() => {
        setMinVersions(FALLBACK_MIN_VERSIONS);
        setMaxVersions(FALLBACK_MAX_VERSIONS);
      });
  }, []);

  const layoutData = [
    { value: "auto", label: "Auto - let the Content Agent choose" },
    ...layouts.map((l) => ({ value: l, label: layoutLabels[l] ?? l })),
  ];

  // Every version of every successfully-generated post gets its own image,
  // one at a time (gentler on the image model than firing them all at
  // once) - entirely in the background behind its own progress toast, same
  // as everything else here. A failure on one version doesn't stop the rest.
  async function generateImagesInBackground(results: api.GenerateContentResultItem[]) {
    if (!token) return;
    const jobs = results.flatMap((r) =>
      r.ok && r.post_id && r.platform && r.versions
        ? r.versions.map((v) => ({ postId: r.post_id!, platform: r.platform!, versionNumber: v.version_number }))
        : [],
    );
    if (jobs.length === 0) return;

    const notifId = `content-images-${Date.now()}`;
    notifications.show({
      id: notifId,
      title: "Generating images...",
      message: `0 of ${jobs.length} done. Feel free to keep working - this runs in the background.`,
      loading: true,
      autoClose: false,
      withCloseButton: false,
    });

    let done = 0;
    let failed = 0;
    for (const job of jobs) {
      try {
        await api.generateImage(token, job.postId, job.platform, job.versionNumber);
        done++;
      } catch {
        failed++;
      }
      notifications.update({
        id: notifId,
        loading: true,
        message: `${done + failed} of ${jobs.length} done${failed ? ` (${failed} failed)` : ""}.`,
      });
    }

    notifications.update({
      id: notifId,
      loading: false,
      autoClose: failed > 0 ? false : 6000,
      color: done === 0 ? "red" : failed > 0 ? "yellow" : "green",
      title: done > 0 ? "Images ready" : "Image generation failed",
      message: (
        <Stack gap={8}>
          <Text size="sm">
            {done > 0
              ? `${done} image${done === 1 ? "" : "s"} generated${failed ? `, ${failed} failed` : ""}.`
              : "No images could be generated."}
          </Text>
          {done > 0 && (
            <Button size="xs" variant="white" color="dark" onClick={() => navigate("/content")}>
              View in Content
            </Button>
          )}
        </Stack>
      ),
    });
  }

  // Fires the request and leaves it running in the background - closing this
  // modal right away so generating content never blocks the rest of the app.
  // Progress/result shows as an updating toast instead of a blocking dialog.
  function handleGenerate() {
    if (!token || topicIds.length === 0) return;
    const ids = topicIds;
    const count = ids.length;
    const requestedVersions = Math.max(minVersions, Math.min(maxVersions, Number(versionCount) || minVersions));
    onClose();

    const notifId = `content-generate-${Date.now()}`;
    notifications.show({
      id: notifId,
      title: "Generating content...",
      message: `Writing ${count} post${count === 1 ? "" : "s"} for ${platform} (${requestedVersions} version${
        requestedVersions === 1 ? "" : "s"
      } each). Feel free to keep working - this runs in the background.`,
      loading: true,
      autoClose: false,
      withCloseButton: false,
    });

    api
      .generateContent(token, ids, platform, requestedVersions, layout)
      .then(({ results }) => {
        const okCount = results.filter((r) => r.ok).length;
        const failCount = results.length - okCount;

        notifications.update({
          id: notifId,
          loading: false,
          autoClose: failCount > 0 ? false : 6000,
          color: okCount === 0 ? "red" : failCount > 0 ? "yellow" : "green",
          title: okCount > 0 ? "Content ready" : "Content generation failed",
          message: (
            <Stack gap={8}>
              <Text size="sm">
                {okCount > 0
                  ? `${okCount} post${okCount === 1 ? "" : "s"} ready for review${
                      failCount > 0 ? `, ${failCount} failed` : ""
                    }.`
                  : results[0]?.error ?? "No posts could be generated."}
              </Text>
              {okCount > 0 && (
                <Button size="xs" variant="white" color="dark" onClick={() => navigate("/content")}>
                  View in Content
                </Button>
              )}
            </Stack>
          ),
        });
        onGenerated(results);
        generateImagesInBackground(results);
      })
      .catch((err) => {
        notifications.update({
          id: notifId,
          loading: false,
          autoClose: false,
          color: "red",
          title: "Could not reach the Content Agent",
          message: err instanceof ApiError ? err.message : "Please try again.",
        });
      });
  }

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={
        <Group gap={8}>
          <IconSparkles size={18} color="var(--mantine-color-violet-6)" />
          <Text fw={700}>Send to Content Agent</Text>
        </Group>
      }
      centered
      overlayProps={{ backgroundOpacity: 0.55, blur: 6 }}
    >
      <Stack>
        <Text size="sm" c="dimmed">
          {topicIds.length} topic{topicIds.length === 1 ? "" : "s"} selected. The Content Agent will
          write a caption, hashtags, image text and a short internal description for each.
        </Text>

        <Select
          label="Platform"
          data={PLATFORMS}
          value={platform}
          onChange={(v) => v && setPlatform(v)}
          allowDeselect={false}
        />

        <NumberInput
          label="Versions to generate per topic"
          description={`Pick ${minVersions} to ${maxVersions}`}
          min={minVersions}
          max={maxVersions}
          clampBehavior="strict"
          value={versionCount}
          onChange={setVersionCount}
        />

        <Select
          label="Post layout"
          description="What the graphic looks like - boxes, a carousel, a one-page explainer, or an event announcement"
          data={layoutData}
          value={layout}
          onChange={(v) => v && setLayout(v)}
          allowDeselect={false}
        />

        <Group justify="flex-end" mt="xs">
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
          <Button leftSection={<IconSparkles size={16} />} onClick={handleGenerate}>
            Generate
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
