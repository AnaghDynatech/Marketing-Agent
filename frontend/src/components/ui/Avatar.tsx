// Initials in a navy circle. Decorative: the name is always written next to it.
export function Avatar({ name, size = "md" }: { name: string | null | undefined; size?: "xs" | "sm" | "md" }) {
  const initial = (name ?? "").trim().charAt(0).toUpperCase() || "?";
  return (
    <span className="ui-avatar" data-size={size} aria-hidden="true">
      {initial}
    </span>
  );
}
