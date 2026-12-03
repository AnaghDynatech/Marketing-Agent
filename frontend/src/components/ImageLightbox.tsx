import { Modal } from "@mantine/core";
import { IconExternalLink, IconX } from "@tabler/icons-react";

// Full-screen image viewer. The whole picture always fits the window (no scrollbars);
// click outside the image, press Esc or use the close button to leave.
export default function ImageLightbox({ src, onClose }: { src: string | null; onClose: () => void }) {
  return (
    <Modal
      opened={!!src}
      onClose={onClose}
      fullScreen
      withCloseButton={false}
      padding={0}
      radius={0}
      aria-label="Image preview"
      classNames={{ overlay: "ui-lightbox-overlay", content: "ui-lightbox", body: "ui-lightbox-body" }}
    >
      {src && (
        <div className="ui-lightbox-stage" onClick={(e) => e.target === e.currentTarget && onClose()}>
          <div className="ui-lightbox-bar">
            <a className="ui-lightbox-action" href={src} target="_blank" rel="noreferrer">
              <IconExternalLink size={16} stroke={1.75} aria-hidden="true" />
              Open original
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
            <button type="button" className="ui-lightbox-close" onClick={onClose} aria-label="Close image" data-autofocus>
              <IconX size={20} stroke={1.75} aria-hidden="true" />
            </button>
          </div>
          <img className="ui-lightbox-img" src={src} alt="Post image, full size" />
        </div>
      )}
    </Modal>
  );
}
