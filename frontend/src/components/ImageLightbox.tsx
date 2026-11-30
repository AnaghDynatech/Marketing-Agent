import { Modal } from "@mantine/core";

export default function ImageLightbox({
  src,
  onClose,
}: {
  src: string | null;
  onClose: () => void;
}) {
  return (
    <Modal
      opened={!!src}
      onClose={onClose}
      size="auto"
      centered
      padding={0}
      withCloseButton={false}
      overlayProps={{ backgroundOpacity: 0.75, blur: 4 }}
    >
      {src && (
        <img
          src={src}
          alt="Full size"
          style={{ display: "block", maxWidth: "90vw", maxHeight: "90vh" }}
        />
      )}
    </Modal>
  );
}
