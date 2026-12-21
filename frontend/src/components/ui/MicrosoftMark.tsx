// Microsoft's four-square mark, for the "Sign in with Microsoft" button.
// Colours are the --brand-microsoft-* tokens (the same in light and dark).
export function MicrosoftMark({ size = 18 }: { size?: number }) {
  return (
    <svg className="ui-microsoft-mark" width={size} height={size} viewBox="0 0 21 21" aria-hidden="true" focusable="false">
      <rect x="0" y="0" width="10" height="10" fill="var(--brand-microsoft-red)" />
      <rect x="11" y="0" width="10" height="10" fill="var(--brand-microsoft-green)" />
      <rect x="0" y="11" width="10" height="10" fill="var(--brand-microsoft-blue)" />
      <rect x="11" y="11" width="10" height="10" fill="var(--brand-microsoft-yellow)" />
    </svg>
  );
}
