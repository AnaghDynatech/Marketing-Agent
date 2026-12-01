import { useEffect, useState } from "react";
import {
  Title,
  Text,
  Paper,
  Stack,
  Table,
  Badge,
  Button,
  Group,
  Popover,
  Textarea,
  Skeleton,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconCheck, IconX, IconClipboardCheck } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { EmptyState } from "../components/EmptyState";

export default function Approvals() {
  const { token } = useAuth();
  const [requests, setRequests] = useState<api.ApprovalRequestItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [actingOn, setActingOn] = useState<number | null>(null);
  const [rejectingId, setRejectingId] = useState<number | null>(null);
  const [rejectNote, setRejectNote] = useState("");

  async function refresh(silent = false) {
    if (!token) return;
    if (!silent) setLoading(true);
    try {
      const list = await api.listApprovalRequests(token, "pending");
      setRequests(list);
    } catch (err) {
      if (!silent) {
        notifications.show({
          title: "Could not load approval requests",
          message: err instanceof ApiError ? err.message : "Please try again.",
          color: "red",
        });
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
    if (!token) return;
    const interval = setInterval(() => refresh(true), 15_000);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function handleApprove(id: number) {
    if (!token) return;
    setActingOn(id);
    try {
      await api.approveRequest(token, id);
      notifications.show({
        title: "Approved",
        message: "That version now shows up in Approved Content.",
        color: "green",
      });
      await refresh();
    } catch (err) {
      notifications.show({
        title: "Could not approve this request",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    } finally {
      setActingOn(null);
    }
  }

  async function handleReject(id: number) {
    if (!token) return;
    setActingOn(id);
    try {
      await api.rejectRequest(token, id, rejectNote.trim() || undefined);
      notifications.show({
        title: "Rejected",
        message: "The requester can submit this version again later.",
        color: "gray",
      });
      setRejectingId(null);
      setRejectNote("");
      await refresh();
    } catch (err) {
      notifications.show({
        title: "Could not reject this request",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    } finally {
      setActingOn(null);
    }
  }

  return (
    <Stack gap="lg" maw={1200} mx="auto">
      <div>
        <Title order={2}>Approvals</Title>
        <Text c="dimmed" size="sm">
          Versions submitted via "Choose this version" - approve to move them into Approved Content,
          or reject to send them back.
        </Text>
      </div>

      <Paper withBorder radius="md" p="lg">
        {loading ? (
          <Stack>
            <Skeleton height={28} />
            <Skeleton height={28} />
            <Skeleton height={28} />
          </Stack>
        ) : requests.length === 0 ? (
          <EmptyState
            icon={IconClipboardCheck}
            title="Nothing pending."
            description="Approval requests show up here as soon as someone chooses a version."
          />
        ) : (
          <Table.ScrollContainer minWidth={900}>
            <Table verticalSpacing="sm" highlightOnHover stickyHeader stickyHeaderOffset={0}>
              <Table.Thead style={{ backgroundColor: "var(--surface-subtle)" }}>
                <Table.Tr>
                  <Table.Th>Topic</Table.Th>
                  <Table.Th>Platform</Table.Th>
                  <Table.Th>Version</Table.Th>
                  <Table.Th>Requested by</Table.Th>
                  <Table.Th>Requested</Table.Th>
                  <Table.Th />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {requests.map((r) => (
                  <Table.Tr key={r.id}>
                    <Table.Td maw={320}>
                      <Text size="sm" fw={500} lineClamp={1}>
                        {r.topic_name ?? "(topic removed)"}
                      </Text>
                      {r.caption && (
                        <Text size="xs" c="dimmed" lineClamp={1}>
                          {r.caption}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td>
                      <Badge variant="light" color="violet" size="sm">
                        {r.platform}
                      </Badge>
                    </Table.Td>
                    <Table.Td className="ui-tabular">Version {r.version_number}</Table.Td>
                    <Table.Td>
                      <Text size="sm">{r.requested_by}</Text>
                    </Table.Td>
                    <Table.Td className="ui-tabular">
                      <Text size="sm" c="dimmed">
                        {r.requested_at ? new Date(r.requested_at).toLocaleString() : "-"}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Group gap={6} justify="flex-end" wrap="nowrap">
                        <Button
                          size="xs"
                          color="green"
                          leftSection={<IconCheck size={14} />}
                          loading={actingOn === r.id}
                          onClick={() => handleApprove(r.id)}
                        >
                          Approve
                        </Button>
                        <Popover
                          opened={rejectingId === r.id}
                          onChange={(open) => setRejectingId(open ? r.id : null)}
                          withArrow
                          position="bottom-end"
                        >
                          <Popover.Target>
                            <Button
                              size="xs"
                              variant="default"
                              color="red"
                              leftSection={<IconX size={14} />}
                              onClick={() => setRejectingId(r.id)}
                            >
                              Reject
                            </Button>
                          </Popover.Target>
                          <Popover.Dropdown maw={320}>
                            <Textarea
                              label="Reason (optional)"
                              placeholder="Why is this being sent back?"
                              value={rejectNote}
                              onChange={(e) => setRejectNote(e.currentTarget.value)}
                              mb={8}
                              autosize
                              minRows={2}
                            />
                            <Group gap={6} justify="flex-end">
                              <Button
                                size="xs"
                                variant="default"
                                onClick={() => {
                                  setRejectingId(null);
                                  setRejectNote("");
                                }}
                              >
                                Cancel
                              </Button>
                              <Button
                                size="xs"
                                color="red"
                                loading={actingOn === r.id}
                                onClick={() => handleReject(r.id)}
                              >
                                Reject
                              </Button>
                            </Group>
                          </Popover.Dropdown>
                        </Popover>
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
      </Paper>
    </Stack>
  );
}
