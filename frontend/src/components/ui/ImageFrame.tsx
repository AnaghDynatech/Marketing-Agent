import { useState } from "react";
import { IconPhotoOff } from "@tabler/icons-react";

// An image box: shows the whole image (never crops), shimmers until loaded, says
// "Image unavailable" on error, and is a real button when it opens a lightbox.
// With no `src` it draws the token-gradient placeholder with the image's text.
export function ImageFrame({
  src,
  alt,
  placeholderText,
  onOpen,
  openLabel = "View full image",
}: {
  src: string | null | undefined;
  alt: string;
  placeholderText?: string;
  onOpen?: () => void;
  openLabel?: string;
}) {
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [loadedSrc, setLoadedSrc] = useState(src);
  if (src !== loadedSrc) {
    // A new image (e.g. after "Regenerate image") starts loading again.
    setLoadedSrc(src);
    setState("loading");
  }

  if (!src) {
    return (
      <div className="ui-image-frame" data-placeholder>
        <p className="ui-image-placeholder-text">{placeholderText || "No image yet"}</p>
      </div>
    );
  }

  const img = (
    <img
      className="ui-image-frame-img"
      src={src}
      alt={alt}
      data-state={state}
      onLoad={() => setState("ready")}
      onError={() => setState("error")}
    />
  );

  return (
    <div className="ui-image-frame" data-state={state} aria-busy={state === "loading" || undefined}>
      {state === "error" ? (
        <span className="ui-image-frame-error">
          <IconPhotoOff size={22} stroke={1.75} aria-hidden="true" />
          Image unavailable
        </span>
      ) : onOpen ? (
        <button type="button" className="ui-image-frame-button" onClick={onOpen} aria-label={`${openLabel}: ${alt}`}>
          {img}
        </button>
      ) : (
        img
      )}
    </div>
  );
}
