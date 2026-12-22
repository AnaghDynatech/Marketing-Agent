import { useEffect, useState, type ReactNode } from "react";
import { Button, Stack } from "@mantine/core";
import { IconRefresh } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { useAuth } from "../auth/AuthContext";
import { formatDate, formatDateTime, formatRelative } from "../lib/format";
import { notify } from "../lib/notify";
import { getStatus, type Tone } from "../lib/status";
import { ExternalLink } from "./ui/ExternalLink";
import { FactList, type Fact } from "./ui/FactList";
import { Notice, type NoticeTone } from "./ui/Notice";
import { SectionCard } from "./ui/SectionCard";
import { StatusChip } from "./ui/StatusChip";

const NOTICE_TONE: Record<Tone, NoticeTone> = {
  danger: "error",
  warning: "warning",
  info: "info",
  neutral: "info",
  success: "success",
};

function postsTo(status: api.LinkedInStatus): ReactNode {
  if (status.target === "page") {
    const name = `Company page ${status.organization_id ?? ""}`.trim();
    return status.page_url ? (
      <ExternalLink href={status.page_url} size="sm">
        {name}
      </ExternalLink>
    ) : (
      name
    );
  }
  if (status.target === "profile") {
    return status.author_name ? (
      <>
        {status.profile_url ? (
          <ExternalLink href={status.profile_url} size="sm">
            {status.author_name}
          </ExternalLink>
        ) : (
          status.author_name
        )}
        <span className="ui-facts-note">personal profile</span>
      </>
    ) : (
      "The personal profile of whoever made the token"
    );
  }
  return "—";
}

function tokenExpiry(status: api.LinkedInStatus): ReactNode {
  if (!status.expires_at) return status.configured ? <span className="ui-facts-note">Not known</span> : "—";
  const date = <span title={formatDateTime(status.expires_at)}>{formatDate(status.expires_at)}</span>;
  if (status.state === "token_expired") {
    return (
      <>
        {date}
        <span className="ui-facts-note">expired</span>
      </>
    );
  }
  const days = status.days_left;
  const left = days === null ? null : days === 0 ? "less than a day left" : `${days} day${days === 1 ? "" : "s"} left`;
  return (
    <>
      {date}
      {left && <span className="ui-facts-note">{left}</span>}
    </>
  );
}

const SKELETON_FACTS: Fact[] = [
  {
    label: "Status",
    value: <span className="ui-sk ui-sk-text">Expires soon</span>,
  },
  {
    label: "Posts to",
    value: <span className="ui-sk ui-sk-text">Firstname Lastname personal profile</span>,
  },
  {
    label: "Token expires",
    value: <span className="ui-sk ui-sk-text">20 Feb 2027 60 days left</span>,
  },
];

// Admin page: whether the app can post to LinkedIn now. Read-only: the settings and token live in
// backend/.env, so every fix is "change .env, restart the backend"; Check again asks LinkedIn at once.
export function LinkedInStatusCard() {
  const { token } = useAuth();
  const [status, setStatus] = useState<api.LinkedInStatus | null>(null); // null until the first answer
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  async function load(refresh: boolean) {
    if (!token) return;
    setLoading(true);
    try {
      setStatus(await api.linkedinStatus(token, refresh));
      setLoadError(null);
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Please try again.";
      setLoadError(message);
      // With a status already on screen, keep it and say so in a toast; otherwise the card shows the error.
      if (status !== null) notify.error({ title: "Couldn't check LinkedIn again", message });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  let body: ReactNode;
  if (status === null && loadError === null) {
    body = (
      <div aria-hidden="true">
        <FactList facts={SKELETON_FACTS} />
      </div>
    );
  } else if (status === null) {
    body = <Notice tone="error">Couldn't ask the backend whether LinkedIn is ready. {loadError}</Notice>;
  } else {
    const tone = getStatus("linkedin", status.state).tone;
    body = (
      <Stack gap="md">
        <FactList
          label="LinkedIn posting"
          facts={[
            {
              label: "Status",
              value: <StatusChip kind="linkedin" value={status.state} />,
            },
            { label: "Posts to", value: postsTo(status) },
            { label: "Token expires", value: tokenExpiry(status) },
          ]}
        />
        {status.message && <Notice tone={NOTICE_TONE[tone]}>{status.message}</Notice>}
      </Stack>
    );
  }

  return (
    <SectionCard
      title="LinkedIn posting"
      caption={
        status ? (
          <>
            Settings live in backend/.env · checked{" "}
            <span title={formatDateTime(status.checked_at)}>{formatRelative(status.checked_at)}</span>
          </>
        ) : (
          "Settings live in backend/.env"
        )
      }
      busy={loading}
      actions={
        <Button
          variant="default"
          size="sm"
          leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
          onClick={() => load(true)}
          loading={loading && status !== null}
          disabled={loading}
        >
          Check again
        </Button>
      }
    >
      {body}
    </SectionCard>
  );
}
