import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button, Menu, ScrollArea } from "@mantine/core";
import { IconBell, IconBellRinging } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { IconButton } from "./ui/IconButton";
import { EmptyPanel } from "./ui/EmptyPanel";
import { formatDateTime, formatRelative } from "../lib/format";

const POLL_INTERVAL_MS = 20_000;

// Bell icon in the header: fetched on mount, every time the dropdown opens,
// and polled every 20s in the background so the unread badge updates live
// without a manual page refresh. Clicking a notification marks it read and,
// if it has a link (e.g. an approval request pointing at the post),
// navigates there.
export function NotificationBell() {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [items, setItems] = useState<api.Notification[]>([]);
  const [opened, setOpened] = useState(false);

  async function refresh() {
    if (!token) return;
    try {
      setItems(await api.listNotifications(token));
    } catch {
      // Silent - a failed notification fetch shouldn't interrupt anything else.
    }
  }

  useEffect(() => {
    refresh();
    if (!token) return;
    const interval = setInterval(refresh, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const unreadCount = items.filter((n) => !n.is_read).length;

  async function handleOpen(isOpen: boolean) {
    setOpened(isOpen);
    if (isOpen) await refresh();
  }

  async function handleClick(n: api.Notification) {
    if (!token) return;
    if (!n.is_read) {
      setItems((prev) => prev.map((x) => (x.id === n.id ? { ...x, is_read: true } : x)));
      api.markNotificationRead(token, n.id).catch(() => {});
    }
    setOpened(false);
    if (n.link) navigate(n.link);
  }

  async function handleMarkAllRead() {
    if (!token) return;
    setItems((prev) => prev.map((x) => ({ ...x, is_read: true })));
    try {
      await api.markAllNotificationsRead(token);
    } catch {
      // Not critical - next refresh re-syncs the real state.
    }
  }

  const bellLabel = unreadCount > 0 ? `Notifications, ${unreadCount} unread` : "Notifications";

  return (
    <span className="ui-bell">
      <Menu width={360} position="bottom-end" opened={opened} onChange={handleOpen}>
        <Menu.Target>
          <IconButton label={bellLabel} noTooltip>
            {unreadCount > 0 ? (
              <IconBellRinging size={20} stroke={1.75} aria-hidden="true" />
            ) : (
              <IconBell size={20} stroke={1.75} aria-hidden="true" />
            )}
          </IconButton>
        </Menu.Target>
        <Menu.Dropdown className="ui-notif-dropdown">
          <div className="ui-notif-head">
            <span className="ui-notif-title">Notifications</span>
            {unreadCount > 0 && (
              <Button size="compact-sm" variant="subtle" onClick={handleMarkAllRead}>
                Mark all read
              </Button>
            )}
          </div>
          <ScrollArea.Autosize mah={360}>
            {items.length === 0 ? (
              <EmptyPanel compact icon={IconBell} title="No notifications yet." />
            ) : (
              items.map((n) => (
                <Menu.Item
                  key={n.id}
                  className="ui-notif-item"
                  data-unread={!n.is_read || undefined}
                  onClick={() => handleClick(n)}
                >
                  <span className="ui-notif-dot" aria-hidden="true" />
                  <span className="ui-notif-body">
                    <span className="ui-notif-message">
                      {!n.is_read && <span className="sr-only">Unread: </span>}
                      {n.message}
                    </span>
                    {n.created_at && (
                      <span className="ui-notif-time" title={formatDateTime(n.created_at)}>
                        {formatRelative(n.created_at)}
                      </span>
                    )}
                  </span>
                </Menu.Item>
              ))
            )}
          </ScrollArea.Autosize>
        </Menu.Dropdown>
      </Menu>
      {unreadCount > 0 && (
        <span className="ui-count-badge" aria-hidden="true">
          {unreadCount > 9 ? "9+" : unreadCount}
        </span>
      )}
    </span>
  );
}
