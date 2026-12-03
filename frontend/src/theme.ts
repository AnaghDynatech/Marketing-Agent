// Mantine theme for the calm-dashboard-ui design system.
//
// src/tokens.css is the single source of truth for colour. Mantine reads it:
//  - colour tuples below point at --palette-* tokens (no literals here);
//  - cssVariablesResolver maps Mantine's own variables (body, text, dimmed,
//    borders, anchor, primary) to semantic tokens for light and dark;
//  - variantColorResolver maps every Mantine colour name a page passes
//    (green, red, yellow, blue, gray, violet...) to the matching status /
//    action tokens, so existing colour props already follow the token system
//    until each page is migrated to StatusChip / notify.
// Component looks live in src/styles/ui/*.css and are attached through
// `classNames` here, so every existing usage changes at once.
import {
  Accordion,
  ActionIcon,
  Alert,
  AppShell,
  Badge,
  Button,
  Card,
  Checkbox,
  Combobox,
  createTheme,
  defaultVariantColorsResolver,
  Divider,
  Input,
  InputWrapper,
  Menu,
  Modal,
  NavLink,
  Notification,
  Pagination,
  Paper,
  Popover,
  SegmentedControl,
  Select,
  Skeleton,
  Slider,
  Switch,
  Table,
  Tabs,
  TagsInput,
  Tooltip,
  type ButtonVariant,
  type ActionIconVariant,
  type CSSVariablesResolver,
  type MantineColorsTuple,
  type MantineTransition,
  type VariantColorsResolver,
} from "@mantine/core";

// Custom `danger` variant (outlined red) for Button and ActionIcon.
type ExtendedButtonVariant = ButtonVariant | "danger";
type ExtendedActionIconVariant = ActionIconVariant | "danger";
declare module "@mantine/core" {
  export interface ButtonProps {
    variant?: ExtendedButtonVariant;
  }
  export interface ActionIconProps {
    variant?: ExtendedActionIconVariant;
  }
}

const tuple = (names: string[]) => names.map((n) => `var(--palette-${n})`) as unknown as MantineColorsTuple;

// Mirrors --palette-blue-*: change those tokens to re-brand.
const brand = tuple(["blue-50", "blue-100", "blue-200", "blue-300", "blue-400", "blue-500", "blue-600", "blue-700", "blue-800", "blue-900"]);
// Mantine's dark scale (body, inputs, borders in dark mode) on the midnight palette (tokens.css).
const dark = tuple(["midnight-100", "midnight-300", "midnight-400", "slate-500", "midnight-600", "midnight-700", "midnight-750", "midnight-800", "midnight-900", "midnight-950"]);

// ---------------------------------------------------------------------------
// Mantine variables -> semantic tokens (same map for both schemes: the tokens
// themselves switch under [data-mantine-color-scheme='dark']).
// ---------------------------------------------------------------------------
const tokenVariables = {
  "--mantine-color-body": "var(--surface-raised)",
  "--mantine-color-text": "var(--text-primary)",
  "--mantine-color-dimmed": "var(--text-secondary)",
  "--mantine-color-placeholder": "var(--text-tertiary)",
  "--mantine-color-anchor": "var(--text-link)",
  "--mantine-color-error": "var(--status-danger-text)",
  "--mantine-color-default": "var(--surface-raised)",
  "--mantine-color-default-hover": "var(--surface-hover-strong)",
  "--mantine-color-default-color": "var(--text-primary)",
  "--mantine-color-default-border": "var(--border-default)",
  "--mantine-primary-color-filled": "var(--action-primary)",
  "--mantine-primary-color-filled-hover": "var(--action-primary-strong)",
  "--mantine-primary-color-light": "color-mix(in srgb, var(--action-primary) 10%, transparent)",
  "--mantine-primary-color-light-hover": "color-mix(in srgb, var(--action-primary) 16%, transparent)",
  "--mantine-primary-color-light-color": "var(--text-link)",
};

export const cssVariablesResolver: CSSVariablesResolver = () => ({
  variables: {},
  light: tokenVariables,
  dark: tokenVariables,
});

// ---------------------------------------------------------------------------
// Colour name -> tone. Status colour means the same thing everywhere.
// ---------------------------------------------------------------------------
type Tone = "action" | "success" | "warning" | "danger" | "info" | "neutral";
const TONE_BY_COLOR: Record<string, Tone> = {
  brand: "action",
  violet: "action",
  grape: "action",
  indigo: "action",
  blue: "info",
  cyan: "info",
  green: "success",
  teal: "success",
  lime: "success",
  yellow: "warning",
  orange: "warning",
  red: "danger",
  pink: "danger",
  gray: "neutral",
  dark: "neutral",
};

const mix = (token: string, pct: number) => `color-mix(in srgb, var(${token}) ${pct}%, transparent)`;

export const variantColorResolver: VariantColorsResolver = (input) => {
  const { variant } = input;

  if (variant === "danger") {
    return {
      background: "var(--surface-raised)",
      hover: "var(--status-danger-bg)",
      color: "var(--status-danger-text)",
      border: "1px solid var(--status-danger-border)",
    };
  }

  const name = (input.color ?? input.theme.primaryColor).split(".")[0];
  const tone = TONE_BY_COLOR[name];
  if (!tone) return defaultVariantColorsResolver(input);

  if (tone === "action") {
    switch (variant) {
      case "filled":
        return {
          background: "var(--action-primary-gradient)",
          hover: "var(--action-primary-gradient)",
          color: "var(--text-on-accent)",
          border: "1px solid transparent",
        };
      case "light":
        return {
          background: mix("--action-primary", 10),
          hover: mix("--action-primary", 16),
          color: "var(--text-link)",
          border: "1px solid transparent",
        };
      case "outline":
        return {
          background: "transparent",
          hover: mix("--action-primary", 6),
          color: "var(--text-link)",
          border: "1px solid var(--action-primary)",
        };
      case "subtle":
        return {
          background: "transparent",
          hover: "var(--surface-field)",
          color: "var(--text-secondary)",
          hoverColor: "var(--text-primary)",
          border: "1px solid transparent",
        };
      default:
        return defaultVariantColorsResolver(input);
    }
  }

  const s = (k: string) => `var(--status-${tone}-${k})`;
  switch (variant) {
    case "filled":
      // -text shade as the fill keeps >= 4.5:1 with --surface-raised text in both schemes.
      return { background: s("text"), hover: s("solid"), color: "var(--surface-raised)", border: "1px solid transparent" };
    case "light":
      return { background: s("bg"), hover: s("bg-hover"), color: s("text"), border: `1px solid ${s("border")}` };
    case "outline":
      return { background: "transparent", hover: s("bg"), color: s("text"), border: `1px solid ${s("border")}` };
    case "subtle":
      return { background: "transparent", hover: s("bg"), color: s("text"), border: "1px solid transparent" };
    default:
      return defaultVariantColorsResolver(input);
  }
};

// ---------------------------------------------------------------------------
// Size scales (control heights from the skill: 32 sm / 36 md / 40 field / 48 hero)
// ---------------------------------------------------------------------------
type Sized = { size?: unknown; radius?: unknown };

const BUTTON_SIZES: Record<string, [height: string, fz: string, px: string, radius: string]> = {
  "compact-xs": ["28px", "12px", "10px", "8px"],
  "compact-sm": ["32px", "13px", "12px", "8px"],
  xs: ["32px", "13px", "12px", "8px"],
  sm: ["36px", "14px", "14px", "10px"],
  md: ["40px", "14px", "16px", "10px"], // pairs with 40px fields (filter bands, banners)
  lg: ["44px", "15px", "18px", "10px"],
  xl: ["48px", "15px", "20px", "12px"],
};

const ACTION_ICON_SIZES: Record<string, [size: string, radius: string]> = {
  xs: ["28px", "8px"],
  sm: ["32px", "8px"],
  md: ["36px", "10px"],
  lg: ["40px", "10px"],
  xl: ["44px", "12px"],
};

const INPUT_SIZES: Record<string, [height: string, fz: string, radius: string]> = {
  xs: ["32px", "13px", "8px"],
  sm: ["40px", "14px", "10px"],
  md: ["40px", "14px", "10px"],
  lg: ["48px", "15px", "10px"],
};

const sizeKey = (p: Sized, fallback: string) => (typeof p.size === "string" ? p.size : fallback);

// Dialog enter: translateY(8px) scale(.98) -> none, 180ms.
const dialogTransition: MantineTransition = {
  in: { opacity: 1, transform: "none" },
  out: { opacity: 0, transform: "translateY(8px) scale(0.98)" },
  transitionProperty: "opacity, transform",
};

const comboboxClassNames = { dropdown: "ui-popover ui-combobox", option: "ui-option" };

export const theme = createTheme({
  colors: { brand, violet: brand, dark },
  primaryColor: "brand",
  primaryShade: { light: 5, dark: 5 },
  variantColorResolver,
  autoContrast: false,
  focusRing: "auto",
  cursorType: "pointer",
  respectReducedMotion: true,

  fontFamily: "Outfit, system-ui, sans-serif",
  headings: {
    fontFamily: "Outfit, system-ui, sans-serif",
    fontWeight: "600",
    sizes: {
      h1: { fontSize: "22px", lineHeight: "1.25", fontWeight: "700" },
      h2: { fontSize: "17px", lineHeight: "1.3" },
      h3: { fontSize: "15px", lineHeight: "1.35" },
      h4: { fontSize: "14px", lineHeight: "1.4" },
      h5: { fontSize: "13px", lineHeight: "1.4" },
      h6: { fontSize: "12px", lineHeight: "1.4" },
    },
  },
  fontSizes: { xs: "11px", sm: "12px", md: "14px", lg: "15px", xl: "17px" },
  lineHeights: { xs: "1.4", sm: "1.5", md: "1.45", lg: "1.45", xl: "1.35" },
  radius: { xs: "4px", sm: "8px", md: "10px", lg: "12px", xl: "16px" },
  defaultRadius: "md",
  spacing: { xs: "6px", sm: "10px", md: "14px", lg: "18px", xl: "24px" },
  shadows: {
    xs: "var(--elevation-control)",
    sm: "var(--elevation-card)",
    md: "var(--elevation-card-hover)",
    lg: "var(--elevation-popover)",
    xl: "var(--elevation-modal)",
  },

  components: {
    // ---- Buttons ----
    Button: Button.extend({
      // Explicit default so variantColorResolver always runs (primary = gradient).
      defaultProps: { variant: "filled" },
      classNames: { root: "ui-btn", section: "ui-btn-section" },
      vars: (_theme, props) => {
        const s = BUTTON_SIZES[sizeKey(props, "sm")];
        if (!s) return { root: {} };
        return {
          root: {
            "--button-height": s[0],
            "--button-fz": s[1],
            "--button-padding-x": s[2],
            ...(props.radius === undefined ? { "--button-radius": s[3] } : {}),
          },
        };
      },
    }),
    ActionIcon: ActionIcon.extend({
      defaultProps: { variant: "filled" },
      classNames: { root: "ui-icon-btn" },
      vars: (_theme, props) => {
        const s = ACTION_ICON_SIZES[sizeKey(props, "md")];
        if (!s) return { root: {} };
        return { root: { "--ai-size": s[0], ...(props.radius === undefined ? { "--ai-radius": s[1] } : {}) } };
      },
    }),

    // ---- Fields (Input/InputWrapper are shared by TextInput, PasswordInput,
    // NumberInput, Textarea, Select, TagsInput, DatePickerInput) ----
    Input: Input.extend({
      classNames: { input: "ui-input", section: "ui-input-section" },
      vars: (_theme, props) => {
        const s = INPUT_SIZES[sizeKey(props, "sm")];
        if (!s) return { wrapper: {} };
        return {
          wrapper: {
            "--input-height": s[0],
            "--input-fz": s[1],
            ...(props.radius === undefined ? { "--input-radius": s[2] } : {}),
          },
        };
      },
    }),
    InputWrapper: InputWrapper.extend({
      classNames: { label: "ui-field-label", description: "ui-field-description", error: "ui-field-error", required: "ui-field-required" },
    }),
    Select: Select.extend({ classNames: comboboxClassNames }),
    TagsInput: TagsInput.extend({ classNames: { ...comboboxClassNames, pill: "ui-tag-pill" } }),
    Combobox: Combobox.extend({ classNames: comboboxClassNames }),

    // ---- Choice controls ----
    SegmentedControl: SegmentedControl.extend({
      classNames: { root: "ui-segmented", indicator: "ui-segmented-indicator", label: "ui-segmented-label", control: "ui-segmented-control" },
      vars: () => ({ root: { "--sc-radius": "10px", "--sc-font-size": "14px" } }),
    }),
    Tabs: Tabs.extend({
      classNames: { root: "ui-tabs", list: "ui-tabs-list", tab: "ui-tab", tabSection: "ui-tab-section" },
    }),
    Switch: Switch.extend({
      classNames: { track: "ui-switch-track", input: "ui-switch-input", thumb: "ui-switch-thumb", label: "ui-switch-label" },
      vars: (_theme, props) =>
        props.size === "lg" || props.size === "xl"
          ? { root: {} }
          : {
              root: {
                "--switch-height": "20px",
                "--switch-width": "36px",
                "--switch-thumb-size": "16px",
                "--switch-radius": "999px",
                "--switch-label-font-size": "13px",
                "--switch-track-label-padding": "2px",
              },
            },
    }),
    Checkbox: Checkbox.extend({
      classNames: { input: "ui-checkbox-input", label: "ui-checkbox-label" },
      vars: (_theme, props) =>
        props.size === "lg" || props.size === "xl"
          ? { root: {} }
          : { root: { "--checkbox-size": "16px", "--checkbox-radius": "4px" } },
    }),
    Slider: Slider.extend({ classNames: { track: "ui-slider-track", thumb: "ui-slider-thumb", label: "ui-slider-label" } }),
    Pagination: Pagination.extend({
      classNames: { control: "ui-page-control" },
      vars: () => ({ root: { "--pagination-control-size": "32px", "--pagination-control-fz": "13px", "--pagination-control-radius": "8px" } }),
    }),
    NavLink: NavLink.extend({ classNames: { root: "ui-navlink", label: "ui-navlink-label", section: "ui-navlink-section" } }),

    // ---- Surfaces & data ----
    Card: Card.extend({ defaultProps: { radius: "xl" }, classNames: { root: "ui-card" } }),
    Paper: Paper.extend({ classNames: { root: "ui-paper" } }),
    Badge: Badge.extend({ classNames: { root: "ui-badge", section: "ui-badge-section" } }),
    Table: Table.extend({
      classNames: { table: "ui-table", thead: "ui-table-thead", th: "ui-table-th", td: "ui-table-td", tr: "ui-table-tr" },
      vars: () => ({
        table: {
          "--table-vertical-spacing": "10px",
          "--table-horizontal-spacing": "14px",
          "--table-border-color": "var(--border-default)",
          "--table-highlight-on-hover-color": "var(--surface-hover)",
          "--table-striped-color": "var(--surface-subtle)",
        },
      }),
    }),
    Skeleton: Skeleton.extend({ defaultProps: { radius: "sm" }, classNames: { root: "ui-skeleton" } }),
    Alert: Alert.extend({
      defaultProps: { radius: "lg" },
      classNames: { root: "ui-alert", title: "ui-alert-title", message: "ui-alert-message", icon: "ui-alert-icon" },
    }),
    Divider: Divider.extend({ classNames: { root: "ui-divider" } }),
    Accordion: Accordion.extend({ classNames: { item: "ui-accordion-item", control: "ui-accordion-control" } }),
    AppShell: AppShell.extend({
      classNames: { root: "ui-appshell", main: "ui-appshell-main", header: "ui-appshell-header", navbar: "ui-appshell-navbar" },
    }),

    // ---- Overlays ----
    Modal: Modal.extend({
      defaultProps: {
        radius: "xl",
        overlayProps: { blur: 2 },
        transitionProps: { transition: dialogTransition, duration: 180, timingFunction: "ease-out" },
      },
      classNames: {
        overlay: "ui-modal-overlay",
        content: "ui-modal-content",
        header: "ui-modal-header",
        title: "ui-modal-title",
        body: "ui-modal-body",
        close: "ui-modal-close",
      },
    }),
    Popover: Popover.extend({ defaultProps: { radius: "lg", shadow: "lg" }, classNames: { dropdown: "ui-popover" } }),
    Menu: Menu.extend({
      defaultProps: { radius: "md", shadow: "lg" },
      classNames: { dropdown: "ui-popover ui-menu", item: "ui-menu-item", label: "ui-menu-label", divider: "ui-menu-divider" },
    }),
    Tooltip: Tooltip.extend({ defaultProps: { radius: "sm" }, classNames: { tooltip: "ui-tooltip" } }),
    Notification: Notification.extend({
      defaultProps: { radius: "lg" },
      classNames: { root: "ui-toast", title: "ui-toast-title", description: "ui-toast-description", closeButton: "ui-toast-close" },
    }),
  },
});
