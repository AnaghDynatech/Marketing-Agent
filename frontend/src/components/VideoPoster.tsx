import { useState } from "react";
import { IconMovie } from "@tabler/icons-react";
import * as api from "../api";

// A saved video's still (JPEG from the API); a plain tile when there is none (or it can't load). Sits inside
// .ui-saved-poster (the Saved videos and Approved pages' cards).
export function VideoPoster({ url }: { url: string | null }) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  if (!url || failedUrl === url) {
    return (
      <span className="ui-saved-poster-empty">
        <IconMovie size={26} stroke={1.5} />
      </span>
    );
  }
  return <img src={api.apiUrl(url)} alt="" loading="lazy" decoding="async" onError={() => setFailedUrl(url)} />;
}
