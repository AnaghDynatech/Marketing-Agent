import { Button } from "@mantine/core";
import { IconDownload, IconRefresh } from "@tabler/icons-react";
import * as api from "../api";

// Download as a plain link: the browser saves the file itself (fine for a 4K video of hundreds of MB).
export function DownloadButton({ links, error, onRetry }: { links: api.SavedVideoLinks | null; error: string | null; onRetry: () => void }) {
  if (error) {
    return (
      <Button variant="default" leftSection={<IconRefresh size={18} stroke={1.75} aria-hidden="true" />} onClick={onRetry}>
        Try again
      </Button>
    );
  }
  if (!links) {
    return (
      <Button variant="default" loading leftSection={<IconDownload size={18} stroke={1.75} aria-hidden="true" />}>
        Download video
      </Button>
    );
  }
  return (
    <Button
      component="a"
      href={api.apiUrl(links.download_url)}
      target="_blank"
      rel="noreferrer"
      variant="default"
      leftSection={<IconDownload size={18} stroke={1.75} aria-hidden="true" />}
    >
      Download video
    </Button>
  );
}
