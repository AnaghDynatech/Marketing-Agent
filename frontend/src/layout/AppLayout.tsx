import { Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  AppShell,
  Group,
  Text,
  NavLink,
  Avatar,
  Menu,
  ActionIcon,
  Burger,
  useMantineColorScheme,
  Badge,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import {
  IconSparkles,
  IconDatabase,
  IconList,
  IconFileText,
  IconCircleCheck,
  IconPhoto,
  IconSun,
  IconMoon,
  IconLogout,
  IconUser,
  IconClipboardCheck,
  IconShieldLock,
} from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import { NotificationBell } from "../components/NotificationBell";

const NAV_ITEMS: { to: string; label: string; icon: typeof IconSparkles; roles?: string[] }[] = [
  { to: "/", label: "Research Agent", icon: IconSparkles },
  { to: "/topics", label: "Topics", icon: IconList },
  { to: "/content", label: "Content", icon: IconFileText },
  { to: "/approved", label: "Approved", icon: IconCircleCheck },
  { to: "/approvals", label: "Approvals", icon: IconClipboardCheck, roles: ["marketing_head", "admin"] },
  { to: "/assets", label: "Brand Assets", icon: IconPhoto },
  { to: "/sources", label: "Sources", icon: IconDatabase },
  { to: "/admin", label: "Security Roles", icon: IconShieldLock, roles: ["admin"] },
];

export default function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [opened, { toggle }] = useDisclosure();
  const { colorScheme, toggleColorScheme } = useMantineColorScheme();
  const visibleNavItems = NAV_ITEMS.filter((item) => !item.roles || (user && item.roles.includes(user.role)));

  return (
    <AppShell
      header={{ height: 60 }}
      navbar={{ width: 240, breakpoint: "sm", collapsed: { mobile: !opened } }}
      padding="lg"
    >
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between">
          <Group>
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" />
            <IconSparkles size={22} color="var(--mantine-color-violet-6)" />
            <Text fw={700} size="lg">
              Marketing Agent
            </Text>
            <Badge variant="light" color="violet" size="sm">
              Dynatech
            </Badge>
          </Group>

          <Group>
            <ActionIcon
              variant="subtle"
              color="gray"
              onClick={() => toggleColorScheme()}
              aria-label="Toggle color scheme"
            >
              {colorScheme === "dark" ? <IconSun size={18} /> : <IconMoon size={18} />}
            </ActionIcon>

            <NotificationBell />

            <Menu shadow="md" width={200} position="bottom-end">
              <Menu.Target>
                <Group gap={8} style={{ cursor: "pointer" }}>
                  <Avatar color="violet" radius="xl" size={32}>
                    {(user?.name ?? "?").slice(0, 1).toUpperCase()}
                  </Avatar>
                  <Text size="sm" fw={500} visibleFrom="sm">
                    {user?.name}
                  </Text>
                </Group>
              </Menu.Target>
              <Menu.Dropdown>
                <Menu.Label>{user?.email}</Menu.Label>
                <Menu.Item leftSection={<IconUser size={16} />}>
                  Role: {user?.role}
                </Menu.Item>
                <Menu.Divider />
                <Menu.Item
                  color="red"
                  leftSection={<IconLogout size={16} />}
                  onClick={logout}
                >
                  Sign out
                </Menu.Item>
              </Menu.Dropdown>
            </Menu>
          </Group>
        </Group>
      </AppShell.Header>

      <AppShell.Navbar p="md">
        {visibleNavItems.map((item) => (
          <NavLink
            key={item.to}
            label={item.label}
            leftSection={<item.icon size={18} />}
            active={location.pathname === item.to}
            onClick={() => navigate(item.to)}
            variant="filled"
            mb={4}
          />
        ))}
      </AppShell.Navbar>

      <AppShell.Main>
        <Outlet />
      </AppShell.Main>
    </AppShell>
  );
}
