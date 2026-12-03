import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { IconPhotoOff, IconStack2, IconWand } from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import type { ImageLayer } from "../api";
import ImageInpaintEditor from "../components/ImageInpaintEditor";
import LayerEditor from "../components/LayerEditor";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { PanelTabs } from "../components/canvas/CanvasChrome";

interface PendingResult {
  imageLink: string;
  imageUrl: string;
  backgroundImageLink?: string;
  layers?: ImageLayer[];
}

// A dedicated browser window (opened via window.open from EditVersionModal, never a
// sidebar route) so the canvas gets real screen space. "Save as new version" asks for a
// yes/no confirmation, then saves the result as a new version directly, tells the opener
// via postMessage to refresh, and closes itself.
export default function CanvasEditPage() {
  const { token } = useAuth();
  const [params] = useSearchParams();
  const [pendingResult, setPendingResult] = useState<PendingResult | null>(null);
  const [saving, setSaving] = useState(false);
  const [tab, setTab] = useState<"ai" | "layers">("ai");
  const [confirmClose, setConfirmClose] = useState(false);
  const [topicName, setTopicName] = useState<string | null>(null);

  const postId = Number(params.get("postId"));
  const imageLink = params.get("imageLink") ?? "";
  const imageUrl = params.get("imageUrl") ?? "";
  const platform = params.get("platform") ?? "";
  const versionNumber = params.get("version") ?? "";
  const backgroundImageLink = params.get("backgroundImageLink") ?? "";
  const layersParam = params.get("layers") ?? "";

  let initialLayers: ImageLayer[] = [];
  try {
    initialLayers = layersParam ? JSON.parse(layersParam) : [];
  } catch {
    initialLayers = [];
  }
  const hasLayers = !!backgroundImageLink && initialLayers.length > 0;

  // Topic name for the header line (read-only lookup).
  useEffect(() => {
    if (!postId) return;
    api
      .getContentPost(postId)
      .then((post) => setTopicName(post.topic_name))
      .catch(() => setTopicName(null));
  }, [postId]);

  useEffect(() => {
    document.title = `Edit image · Post #${postId}`;
  }, [postId]);

  if (!token || !postId || !imageLink || !imageUrl) {
    return (
      <div className="ui-cv-missing">
        <EmptyPanel
          card
          icon={IconPhotoOff}
          title="Open this window from a version's Edit dialog."
          description="It needs a post and an image to edit."
        />
      </div>
    );
  }

  const meta = [`Post #${postId}`, platform, versionNumber && `Version ${versionNumber}`, topicName]
    .filter(Boolean)
    .join(" · ");
  const fullImageUrl = imageUrl.startsWith("http") ? imageUrl : api.imageUrl(imageUrl);

  // Saving only opens the yes/no confirmation - nothing is saved until the user confirms.
  function postAIResult(link: string, url: string) {
    setPendingResult({ imageLink: link, imageUrl: url });
  }

  // Layers result: same background, new positions - stays layer-editable.
  function postLayersResult(link: string, url: string, newLayers: ImageLayer[]) {
    setPendingResult({ imageLink: link, imageUrl: url, backgroundImageLink, layers: newLayers });
  }

  function requestClose(dirty: boolean) {
    if (dirty) setConfirmClose(true);
    else window.close();
  }

  async function confirmSave() {
    if (!pendingResult || !token || !platform) return;
    setSaving(true);
    try {
      await api.editVersionManual(token, postId, platform, Number(versionNumber), {}, false, {
        imageLink: pendingResult.imageLink,
        backgroundImageLink: pendingResult.backgroundImageLink ?? null,
        layers: pendingResult.layers ?? null,
      });
      window.opener?.postMessage({ type: "image-canvas-version-saved", postId, platform }, window.location.origin);
      window.opener?.focus();
      window.close();
    } catch (err) {
      setSaving(false);
      notify.error({
        title: "Could not save this as a new version",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    }
  }

  const tabs = (
    <PanelTabs
      value={tab}
      onChange={setTab}
      layersCount={initialLayers.length}
      layersAvailable={hasLayers}
      aiIcon={IconWand}
      layersIcon={IconStack2}
    />
  );

  return (
    <>
      <div className="ui-cv-host" hidden={tab !== "ai"}>
        <ImageInpaintEditor
          token={token}
          postId={postId}
          initialImageUrl={fullImageUrl}
          initialImageLink={imageLink}
          meta={meta}
          versionNumber={versionNumber}
          active={tab === "ai" && !pendingResult && !confirmClose}
          tabs={tabs}
          layersAvailable={hasLayers}
          onOpenLayers={() => setTab("layers")}
          saving={saving}
          onApply={postAIResult}
          onClose={requestClose}
        />
      </div>
      {hasLayers && (
        <div className="ui-cv-host" hidden={tab !== "layers"}>
          <LayerEditor
            token={token}
            postId={postId}
            backgroundImageLink={backgroundImageLink}
            backgroundImageUrl={api.imageUrl(`/content/images/${backgroundImageLink}`)}
            initialLayers={initialLayers}
            compareImageUrl={fullImageUrl}
            meta={meta}
            versionNumber={versionNumber}
            active={tab === "layers" && !pendingResult && !confirmClose}
            tabs={tabs}
            saving={saving}
            onApply={postLayersResult}
            onClose={requestClose}
          />
        </div>
      )}

      <ConfirmDialog
        opened={!!pendingResult}
        title="Save as a new version?"
        confirmLabel="Yes, save as new version"
        loading={saving}
        onClose={() => !saving && setPendingResult(null)}
        onConfirm={confirmSave}
      >
        The edited image becomes a new version. Version {versionNumber} stays exactly as it is.
      </ConfirmDialog>

      <ConfirmDialog
        opened={confirmClose}
        title="Close without saving?"
        confirmLabel="Close without saving"
        danger
        onClose={() => setConfirmClose(false)}
        onConfirm={() => window.close()}
      >
        Your edits to this image haven't been saved as a version yet. They'll be lost.
      </ConfirmDialog>
    </>
  );
}
