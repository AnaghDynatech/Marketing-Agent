import { useEffect, useState } from "react";
import { Button, Select, Table } from "@mantine/core";
import { IconRefresh, IconShieldLock, IconUsers } from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api";
import { ApiError } from "../api";
import { LinkedInStatusCard } from "../components/LinkedInStatusCard";
import { Avatar } from "../components/ui/Avatar";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { PageBody, PageHeader } from "../components/ui/PageHeader";
import { TableCard } from "../components/ui/TableCard";
import { ROLE_LABELS, ROLE_OPTIONS, roleLabel } from "../lib/status";

// "5 people · 1 Admin · 1 Director · 3 Users": roles in the order of ROLE_LABELS, none at zero.
function roleSummary(users: api.User[]): string {
  const counts = new Map<string, number>();
  for (const u of users) counts.set(u.role, (counts.get(u.role) ?? 0) + 1);
  const known = Object.keys(ROLE_LABELS).filter((role) => counts.has(role));
  const unknown = [...counts.keys()].filter((role) => !(role in ROLE_LABELS));
  const parts = [...known, ...unknown].map((role) => {
    const n = counts.get(role) ?? 0;
    return `${n} ${roleLabel(role)}${n === 1 ? "" : "s"}`;
  });
  return [`${users.length} ${users.length === 1 ? "person" : "people"}`, ...parts].join(" · ");
}

export default function Admin() {
  const { token } = useAuth();
  // The browser's copy shows at once while the server is asked; null until there is one or the first load succeeds.
  const [users, setUsers] = useState(() => api.peekUsers()?.data ?? null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<number | null>(null);

  async function refresh() {
    if (!token) return;
    setLoading(true);
    try {
      const list = await api.listUsers(token);
      setUsers(list);
      setLoadError(null);
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Please try again.";
      setLoadError(message);
      // With a table already on screen, keep it and say so in a toast; otherwise the card shows the error.
      if (users !== null) notify.error({ title: "Could not refresh the list of people", message });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function handleRoleChange(userId: number, role: string) {
    if (!token || users === null) return;
    const previous = users;
    const mark = () => setUsers((list) => list?.map((u) => (u.id === userId ? { ...u, role } : u)) ?? null);
    mark();
    setSavingId(userId);
    try {
      await api.updateUserRole(token, userId, role);
      mark(); // again: the list may have been read just before the change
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

  const showSkeleton = loading && users === null && loadError === null;

  let body;
  if (showSkeleton) {
    body = (
      <Table className="ui-people-table" aria-busy="true" aria-label="People (loading)">
        <PeopleHead />
        <Table.Tbody>
          {[0, 1, 2, 3].map((i) => (
            <Table.Tr key={i} aria-hidden="true">
              <Table.Td>
                <div className="ui-person">
                  <span className="ui-avatar ui-sk" />
                  <span className="ui-person-text">
                    <span className="ui-person-name ui-sk ui-sk-text">Firstname Lastname</span>
                    <span className="ui-person-detail ui-sk ui-sk-text">firstname.lastname@dynatech.com</span>
                  </span>
                </div>
              </Table.Td>
              <Table.Td>
                <span className="ui-sk ui-person-role-sk">Marketing Head</span>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  } else if (users === null) {
    body = (
      <div className="ui-table-card-pad">
        <Notice
          tone="error"
          action={
            <Button
              variant="default"
              leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
              onClick={refresh}
              loading={loading}
            >
              Retry
            </Button>
          }
        >
          Couldn't load the list of people. {loadError}
        </Notice>
      </div>
    );
  } else if (users.length === 0) {
    body = (
      <EmptyPanel
        icon={IconUsers}
        title="No one can sign in yet"
        description="People appear here once they have a login. Then you can choose each person's role."
      />
    );
  } else {
    body = (
      <Table className="ui-people-table" highlightOnHover aria-label="People and their roles">
        <PeopleHead />
        <Table.Tbody>
          {users.map((u) => (
            <Table.Tr key={u.id}>
              <Table.Td>
                <div className="ui-person">
                  <Avatar name={u.name} />
                  <span className="ui-person-text">
                    <span className="ui-person-name">{u.name}</span>
                    <span className="ui-person-detail" title={u.email}>
                      {u.email}
                    </span>
                  </span>
                </div>
              </Table.Td>
              <Table.Td>
                <Select
                  className="ui-person-role"
                  data={ROLE_OPTIONS}
                  value={u.role}
                  onChange={(v) => v && handleRoleChange(u.id, v)}
                  disabled={savingId === u.id}
                  allowDeselect={false}
                  aria-label={`Role for ${u.name}`}
                />
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    );
  }

  return (
    <>
      <PageHeader
        icon={IconShieldLock}
        eyebrow="Admin"
        title="Security roles"
        description="Choose what each person can do: Users write posts, a Marketing Head and then a Director approve them, and Admins also manage roles."
        refresh={{ label: "Refresh the list of people", onClick: refresh, loading }}
      />
      <PageBody>
        <TableCard
          title="People"
          count={users === null ? undefined : users.length}
          busy={loading}
          summary={
            users === null
              ? showSkeleton
                ? "Loading people…"
                : undefined
              : users.length === 0
                ? undefined
                : `${roleSummary(users)} · a change applies on their next refresh`
          }
        >
          {body}
        </TableCard>
        <LinkedInStatusCard />
      </PageBody>
    </>
  );
}

function PeopleHead() {
  return (
    <Table.Thead>
      <Table.Tr>
        <Table.Th>Person</Table.Th>
        <Table.Th className="ui-people-role-col">Role</Table.Th>
      </Table.Tr>
    </Table.Thead>
  );
}
