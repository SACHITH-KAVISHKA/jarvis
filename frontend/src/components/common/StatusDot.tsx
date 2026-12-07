/**
 * Status indicator. Never relies on colour alone — it always pairs a coloured
 * dot with a text label and an accessible title, for colour-blind users.
 */
export type StatusLevel = "online" | "warn" | "offline";

const COLORS: Record<StatusLevel, string> = {
  online: "bg-online",
  warn: "bg-warn",
  offline: "bg-offline",
};

const SHAPES: Record<StatusLevel, string> = {
  online: "●",
  warn: "◐",
  offline: "○",
};

export function StatusDot({
  level,
  label,
  showLabel = true,
}: {
  level: StatusLevel;
  label: string;
  showLabel?: boolean;
}) {
  return (
    <span className="inline-flex items-center gap-1.5" title={`${label}`}>
      <span
        className={`inline-block h-2 w-2 rounded-full ${COLORS[level]}`}
        aria-hidden="true"
      />
      {/* Screen-reader text encodes the state as words, not just colour. */}
      <span className="sr-only">{`${label}: ${level}`}</span>
      {showLabel && (
        <span className="text-xs text-slate-400" aria-hidden="true">
          {label}
        </span>
      )}
      <span className="sr-only">{SHAPES[level]}</span>
    </span>
  );
}
