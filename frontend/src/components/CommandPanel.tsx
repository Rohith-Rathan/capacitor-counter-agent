import type { MotorCommand } from "../api/client";

export function CommandPanel({ command }: { command: MotorCommand }) {
  const proceed = command === "PROCEED";
  return (
    <div
      data-testid="command-panel"
      className={`rounded-md border-2 px-4 py-3 ${
        proceed ? "border-emerald-500 bg-emerald-50" : "border-red-500 bg-red-50"
      }`}
    >
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-600">
        Simulated conveyor command
      </div>
      <div className="text-2xl font-extrabold text-slate-900">{command}</div>
      <p className="text-xs text-slate-600">
        Simulation only — no real motor or conveyor action is taken.
      </p>
    </div>
  );
}
