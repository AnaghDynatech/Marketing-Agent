import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Modal, Stack, Text, Select, NumberInput, Button } from "@mantine/core";
import { IconSelector, IconSend } from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";

const PLATFORMS = ["LinkedIn"];
const FALLBACK_MIN_VERSIONS = 1;
const FALLBACK_MAX_VERSIONS = 5;
// The backend's GET /content/config says which layouts are offered; today only one-pagers.
const FALLBACK_LAYOUTS = ["one_pager"];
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
  // One version unless the person asks for more (the server's default_versions_per_post).
  const [versionCount, setVersionCount] = useState<number | string>(1);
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
        if (cfg.default_versions_per_post) setVersionCount(cfg.default_versions_per_post);
        if (cfg.layouts?.length) setLayouts(cfg.layouts);
        if (cfg.layout_labels) setLayoutLabels(cfg.layout_labels);
      })
      .catch(() => {
        setMinVersions(FALLBACK_MIN_VERSIONS);
        setMaxVersions(FALLBACK_MAX_VERSIONS);
      });
  }, []);

  // With one layout offered there is nothing to choose: the field shows it, read-only.
  const singleLayout = layouts.length === 1 ? layouts[0] : null;
  const layoutData = singleLayout
    ? [{ value: singleLayout, label: FALLBACK_LAYOUT_LABELS[singleLayout] ?? layoutLabels[singleLayout] ?? singleLayout }]
    : [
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
    notify.loading({
      id: notifId,
      title: "Generating images...",
      message: `0 of ${jobs.length} done. Feel free to keep working - this runs in the background.`,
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
      notify.update({
        id: notifId,
        message: `${done + failed} of ${jobs.length} done${failed ? ` (${failed} failed)` : ""}.`,
      });
    }

    notify.update({
      id: notifId,
      tone: done === 0 ? "danger" : failed > 0 ? "warning" : "success",
      autoClose: failed > 0 ? false : 6000,
      title: done > 0 ? "Images ready" : "Image generation failed",
      message: (
        <Stack gap={8}>
          <Text size="sm">
            {done > 0
              ? `${done} image${done === 1 ? "" : "s"} generated${failed ? `, ${failed} failed` : ""}.`
              : "No images could be generated."}
          </Text>
          {done > 0 && (
            <Button size="sm" variant="default" onClick={() => navigate("/content")}>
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
    notify.loading({
      id: notifId,
      title: "Generating content...",
      message: `Writing ${count} post${count === 1 ? "" : "s"} for ${platform} (${requestedVersions} version${
        requestedVersions === 1 ? "" : "s"
      } each). Feel free to keep working - this runs in the background.`,
    });

    api
      .generateContent(token, ids, platform, requestedVersions, singleLayout ?? layout)
      .then(({ results }) => {
        const okCount = results.filter((r) => r.ok).length;
        const failCount = results.length - okCount;

        notify.update({
          id: notifId,
          tone: okCount === 0 ? "danger" : failCount > 0 ? "warning" : "success",
          autoClose: failCount > 0 ? false : 6000,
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
                <Button size="sm" variant="default" onClick={() => navigate("/content")}>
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
        notify.update({
          id: notifId,
          tone: "danger",
          autoClose: false,
          title: "Could not reach the Content Agent",
          message: err instanceof ApiError ? err.message : "Please try again.",
        });
      });
  }

  return (
    <Modal opened={opened} onClose={onClose} title="Send to Content Agent" size={520} centered>
      <p className="ui-dialog-lede">
        {topicIds.length} topic{topicIds.length === 1 ? "" : "s"} selected. The Content Agent will write a caption,
        hashtags, image text and a short internal description for each. It follows the content rules in the{" "}
        <Link to="/assistant" className="ui-link">
          Assistant's notebook
        </Link>
        .
      </p>

      <div className="ui-dialog-fields">
        <Select
          label="Platform"
          data={PLATFORMS}
          value={platform}
          onChange={(v) => v && setPlatform(v)}
          allowDeselect={false}
          rightSection={<IconSelector size={16} stroke={1.75} aria-hidden="true" />}
        />

        <NumberInput
          label="Versions per topic"
          description={`Pick ${minVersions} to ${maxVersions}`}
          min={minVersions}
          max={maxVersions}
          clampBehavior="strict"
          allowDecimal={false}
          value={versionCount}
          onChange={setVersionCount}
        />

        <Select
          label="Post layout"
          description={
            singleLayout
              ? "The only layout offered for now."
              : "What the graphic looks like: boxes, a carousel, a one-page explainer, or an event announcement."
          }
          data={layoutData}
          value={singleLayout ?? layout}
          onChange={(v) => v && setLayout(v)}
          readOnly={singleLayout !== null}
          allowDeselect={false}
          rightSection={singleLayout ? undefined : <IconSelector size={16} stroke={1.75} aria-hidden="true" />}
        />
      </div>

      <div className="ui-dialog-footer">
        <p className="ui-dialog-footer-note">Runs in the background — you can keep working.</p>
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />} onClick={handleGenerate}>
          Generate
        </Button>
      </div>
    </Modal>
  );
}
