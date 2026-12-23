import { useEffect } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import {
  AppShell,
  Burger,
  Drawer,
  Menu,
  NavLink,
  Tooltip,
  useComputedColorScheme,
  useMantineColorScheme,
} from "@mantine/core";
import { useDisclosure, useHotkeys, useLocalStorage, useMediaQuery } from "@mantine/hooks";
import {
  IconBrandYoutube,
  IconChartBar,
  IconChevronDown,
  IconCircleCheck,
  IconClipboardCheck,
  IconDatabase,
  IconFileText,
  IconListDetails,
  IconMessageChatbot,
  IconLayoutSidebarLeftCollapse,
  IconLogout,
  IconMoon,
  IconMovie,
  IconPhoto,
  IconHistory,
  IconShieldLock,
  IconSparkles,
  IconSun,
  IconVideo,
  type Icon,
} from "@tabler/icons-react";
import { useAuth } from "../auth/AuthContext";
import { NotificationBell } from "../components/NotificationBell";
import { IconButton } from "../components/ui/IconButton";
import { Avatar } from "../components/ui/Avatar";
import { roleLabel } from "../lib/status";
// DynaTech Systems logo, cut from Brand assets' "DT with Microsoft" logo; the dark copy has the navy turned white.
import logoLight from "../assets/dynatech-logo.png";
import logoDark from "../assets/dynatech-logo-dark.png";

interface NavItem {
  to: string;
  label: string;
  icon: Icon;
  roles?: string[];
}

const NAV_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: "Create",
    items: [
      { to: "/", label: "Research Agent", icon: IconSparkles },
      { to: "/topics", label: "Topics", icon: IconListDetails },
      { to: "/videos", label: "Video Agent", icon: IconBrandYoutube },
      { to: "/content", label: "Content", icon: IconFileText },
      { to: "/assistant", label: "Assistant", icon: IconMessageChatbot },
    ],
  },
  {
    title: "Review",
    items: [
      { to: "/approvals", label: "Approvals", icon: IconClipboardCheck, roles: ["marketing_head", "director", "admin"] },
      { to: "/video-approvals", label: "Video approvals", icon: IconVideo, roles: ["marketing_head", "director", "admin"] },
      { to: "/approved", label: "Approved", icon: IconCircleCheck },
    ],
  },
  {
    title: "Library",
    items: [
      { to: "/saved-videos", label: "Saved videos", icon: IconMovie },
      { to: "/assets", label: "Brand assets", icon: IconPhoto },
      { to: "/sources", label: "Sources", icon: IconDatabase },
    ],
  },
  {
    title: "Admin",
    items: [
      { to: "/admin", label: "Security roles", icon: IconShieldLock, roles: ["admin"] },
      { to: "/activity-log", label: "Activity log", icon: IconHistory, roles: ["admin"] },
      { to: "/assistant-usage", label: "Assistant usage", icon: IconChartBar, roles: ["admin"] },
    ],
  },
];

// The Research Agent lives at "/", so it only matches exactly; every other item
// matches its own path and anything under it (/content/posts/12 -> Content).
function isActive(pathname: string, to: string) {
  if (to === "/") return pathname === "/";
  return pathname === to || pathname.startsWith(`${to}/`);
}

// Desktop sidebar breakpoint (Mantine "md" = 62em). Below it the burger opens a drawer.
const NAV_BREAKPOINT = "md";
const NAV_MEDIA_QUERY = "(min-width: 62em)";
const NAV_WIDTH = 280;
const NAV_RAIL_WIDTH = 84;

export default function AppLayout() {
  const { user, logout } = useAuth();
  const location = useLocation();
  const [opened, { toggle, close }] = useDisclosure();
  const isDesktop = useMediaQuery(NAV_MEDIA_QUERY);
  const { setColorScheme } = useMantineColorScheme();
  const computedScheme = useComputedColorScheme("light", { getInitialValueInEffect: true });
  const isDark = computedScheme === "dark";

  // Desktop only: the sidebar collapses to an icon rail (remembered between visits).
  const [railStored, setRailStored] = useLocalStorage({ key: "ma-nav-collapsed", defaultValue: false });
  const rail = Boolean(isDesktop && railStored);
  const toggleRail = () => setRailStored((v) => !v);
  useHotkeys([["mod+B", () => isDesktop && toggleRail()]]);
  const railLabel = rail ? "Expand sidebar" : "Collapse sidebar";

  // Close the drawer when the route changes or the window grows past the breakpoint.
  useEffect(() => {
    close();
  }, [location.pathname, isDesktop, close]);

  const groups = NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter((item) => !item.roles || (user && item.roles.includes(user.role))),
  })).filter((group) => group.items.length > 0);

  const renderNav = (idPrefix: string, collapsible = false) => {
    const collapsed = collapsible && rail;
    return (
    <nav className="ui-nav-panel" aria-label="Main" data-collapsed={collapsed || undefined}>
      {collapsible && isDesktop && (
        <Tooltip label={`${railLabel} (Ctrl+B)`} position="right" openDelay={300}>
          <button
            type="button"
            className="ui-nav-toggle"
            aria-label={railLabel}
            aria-expanded={!rail}
            aria-keyshortcuts="Control+B"
            onClick={toggleRail}
          >
            <IconLayoutSidebarLeftCollapse className="ui-nav-toggle-icon" size={18} stroke={1.75} aria-hidden="true" />
          </button>
        </Tooltip>
      )}
      {groups.map((group) => (
        <div className="ui-nav-group" key={group.title}>
          <p className="ui-nav-section-title" id={`${idPrefix}-${group.title}`}>
            {group.title}
          </p>
          <ul className="ui-nav-list" aria-labelledby={`${idPrefix}-${group.title}`}>
            {group.items.map((item) => {
              const active = isActive(location.pathname, item.to);
              return (
                <li key={item.to}>
                  <Tooltip label={item.label} position="right" disabled={!collapsed} openDelay={150}>
                    <NavLink
                      component={Link}
                      to={item.to}
                      label={item.label}
                      aria-label={collapsed ? item.label : undefined}
                      leftSection={<item.icon size={20} stroke={1.75} aria-hidden="true" />}
                      active={active}
                      aria-current={active ? "page" : undefined}
                      onClick={close}
                    />
                  </Tooltip>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
    );
  };

  const userName = user?.name ?? "";

  return (
    <AppShell
      header={{ height: { base: 60, sm: 68 } }}
      navbar={{ width: rail ? NAV_RAIL_WIDTH : NAV_WIDTH, breakpoint: NAV_BREAKPOINT, collapsed: { mobile: true } }}
      transitionDuration={240}
      transitionTimingFunction="cubic-bezier(.2,.8,.2,1)"
      padding={0}
    >
      <AppShell.Header className="ui-app-header" withBorder={false}>
        <Burger
          opened={opened}
          onClick={toggle}
          hiddenFrom={NAV_BREAKPOINT}
          size="sm"
          aria-label={opened ? "Close navigation" : "Open navigation"}
          aria-expanded={opened}
        />
        <Link to="/" className="ui-app-brand" aria-label="DynaTech Systems Marketing Agent, go to Research Agent">
          <img className="ui-app-logo" src={isDark ? logoDark : logoLight} alt="" width={666} height={93} />
          <span className="ui-product-pill">Marketing Agent</span>
        </Link>

        <div className="ui-app-actions">
          <IconButton
            label={isDark ? "Switch to light mode" : "Switch to dark mode"}
            onClick={() => setColorScheme(isDark ? "light" : "dark")}
          >
            {isDark ? (
              <IconSun size={20} stroke={1.75} aria-hidden="true" />
            ) : (
              <IconMoon size={20} stroke={1.75} aria-hidden="true" />
            )}
          </IconButton>

          <NotificationBell />

          <Menu width={240} position="bottom-end">
            <Menu.Target>
              <button type="button" className="ui-account-btn" aria-label={`Account: ${userName}`}>
                <Avatar name={userName} />
                <span className="ui-account-name">{userName}</span>
                <IconChevronDown className="ui-account-chevron" size={16} stroke={1.75} aria-hidden="true" />
              </button>
            </Menu.Target>
            <Menu.Dropdown>
              <div className="ui-account-meta">
                <div className="ui-account-email">{user?.email}</div>
                <div className="ui-account-role">Role: {roleLabel(user?.role)}</div>
              </div>
              <Menu.Divider />
              <Menu.Item
                data-danger
                leftSection={<IconLogout size={16} stroke={1.75} aria-hidden="true" />}
                onClick={logout}
              >
                Sign out
              </Menu.Item>
            </Menu.Dropdown>
          </Menu>
        </div>
      </AppShell.Header>

      <AppShell.Navbar className="ui-app-navbar" withBorder={false}>
        {renderNav("sidebar", true)}
      </AppShell.Navbar>

      <Drawer.Root opened={opened && !isDesktop} onClose={close} size={296}>
        <Drawer.Overlay className="ui-modal-overlay" />
        <Drawer.Content className="ui-nav-drawer" aria-label="Navigation">
          <Drawer.Body className="ui-nav-drawer-body">{renderNav("drawer")}</Drawer.Body>
        </Drawer.Content>
      </Drawer.Root>

      <AppShell.Main>
        <div className="ui-main">
          <Outlet />
        </div>
      </AppShell.Main>
    </AppShell>
  );
}
