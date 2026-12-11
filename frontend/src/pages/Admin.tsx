import { useEffect, useState } from "react";
import { Title, Text, Paper, Stack, Table, Select, Skeleton, Group } from "@mantine/core";
import { notify } from "../lib/notify";
import { IconUsers } from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { EmptyState } from "../components/EmptyState";
import { RefreshButton } from "../components/ui/RefreshButton";
import { ROLE_OPTIONS } from "../lib/status";

export default function Admin() {
  const { token } = useAuth();
  const [users, setUsers] = useState<api.User[]>([]);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false); // skeletons only before the first load; Refresh keeps the table
  const [savingId, setSavingId] = useState<number | null>(null);

  async function refresh() {
    if (!token) return;
    setLoading(true);
    try {
      const list = await api.listUsers(token);
      setUsers(list);
      setLoaded(true);
    } catch (err) {
      notify.error({
        title: "Could not load users",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function handleRoleChange(userId: number, role: string) {
    if (!token) return;
    const previous = users;
    setUsers((prev) => prev.map((u) => (u.id === userId ? { ...u, role } : u)));
    setSavingId(userId);
    try {
      await api.updateUserRole(token, userId, role);
      notify.success({ title: "Role updated", message: "Takes effect on their next refresh." });
    } catch (err) {
      setUsers(previous);
      notify.error({
        title: "Could not update this role",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setSavingId(null);
    }
  }

  return (
    <Stack gap="lg" maw={1200} mx="auto">
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <div>
          <Title order={2}>Security Roles</Title>
          <Text c="dimmed" size="sm">
            Assign who can submit for approval (User), review and approve/reject (Marketing Head), or
            also manage roles (Admin).
          </Text>
        </div>
        <RefreshButton label="Refresh users" onClick={refresh} loading={loading} />
      </Group>

      <Paper withBorder radius="md" p="lg">
        {loading && !loaded ? (
          <Stack>
            <Skeleton height={28} />
            <Skeleton height={28} />
            <Skeleton height={28} />
          </Stack>
        ) : users.length === 0 ? (
          <EmptyState icon={IconUsers} title="No users found." description="No login users exist yet." />
        ) : (
          <Table verticalSpacing="sm" highlightOnHover>
            <Table.Thead style={{ backgroundColor: "var(--surface-subtle)" }}>
              <Table.Tr>
                <Table.Th>Name</Table.Th>
                <Table.Th>Email</Table.Th>
                <Table.Th>Role</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {users.map((u) => (
                <Table.Tr key={u.id}>
                  <Table.Td>
                    <Text size="sm" fw={500}>
                      {u.name}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm" c="dimmed">
                      {u.email}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Select
                      data={ROLE_OPTIONS}
                      value={u.role}
                      onChange={(v) => v && handleRoleChange(u.id, v)}
                      disabled={savingId === u.id}
                      w={200}
                      allowDeselect={false}
                    />
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Paper>
    </Stack>
  );
}
