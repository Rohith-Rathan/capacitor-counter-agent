import type { InspectionStatus } from "../api/client";

const STYLES: Record<InspectionStatus, { icon: string; cls: string }> = {
  PASS: { icon: "✔", cls: "bg-emerald-100 text-emerald-900 border-emerald-500" },
  FAIL: { icon: "✖", cls: "bg-red-100 text-red-900 border-red-500" },
  UNCERTAIN: { icon: "?", cls: "bg-amber-100 text-amber-900 border-amber-500" },
};

/** Status is conveyed by icon + text + colour, never colour alone. */
export function StatusBadge({ status }: { status: InspectionStatus }) {
  const { icon, cls } = STYLES[status];
  return (
    <span
      role="status"
      aria-label={`Inspection status: ${status}`}
      className={`inline-flex items-center gap-2 rounded-md border-2 px-3 py-1 text-lg font-bold ${cls}`}
    >
      <span aria-hidden="true">{icon}</span>
      {status}
    </span>
  );
}
