import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ActionIcon, Indicator, Menu, Stack, Text, Group, Button, ScrollArea, Box } from "@mantine/core";
import { IconBell, IconBellRinging } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";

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

  return (
    <Menu shadow="md" width={340} position="bottom-end" opened={opened} onChange={handleOpen}>
      <Menu.Target>
        <Indicator
          label={unreadCount > 9 ? "9+" : unreadCount}
          size={16}
          color="red"
          disabled={unreadCount === 0}
          offset={4}
        >
          <ActionIcon variant="subtle" color="gray" aria-label="Notifications">
            {unreadCount > 0 ? <IconBellRinging size={18} /> : <IconBell size={18} />}
          </ActionIcon>
        </Indicator>
      </Menu.Target>
      <Menu.Dropdown p={0}>
        <Group justify="space-between" p="sm" style={{ borderBottom: "1px solid var(--border-default)" }}>
          <Text size="sm" fw={600}>
            Notifications
          </Text>
          {unreadCount > 0 && (
            <Button size="compact-xs" variant="subtle" onClick={handleMarkAllRead}>
              Mark all read
            </Button>
          )}
        </Group>
        <ScrollArea.Autosize mah={360}>
          {items.length === 0 ? (
            <Box p="md">
              <Text size="sm" c="dimmed" ta="center">
                No notifications yet.
              </Text>
            </Box>
          ) : (
            <Stack gap={0}>
              {items.map((n) => (
                <Box
                  key={n.id}
                  p="sm"
                  onClick={() => handleClick(n)}
                  style={{
                    cursor: "pointer",
                    backgroundColor: n.is_read ? undefined : "var(--mantine-primary-color-light)",
                    borderBottom: "1px solid var(--border-default)",
                  }}
                >
                  <Text size="sm" fw={n.is_read ? 400 : 600}>
                    {n.message}
                  </Text>
                  {n.created_at && (
                    <Text size="xs" c="dimmed" mt={2} className="ui-tabular">
                      {new Date(n.created_at).toLocaleString()}
                    </Text>
                  )}
                </Box>
              ))}
            </Stack>
          )}
        </ScrollArea.Autosize>
      </Menu.Dropdown>
    </Menu>
  );
}
