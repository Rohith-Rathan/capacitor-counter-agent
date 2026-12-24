export function SimulationBanner() {
  return (
    <div
      role="note"
      className="border-b border-amber-300 bg-amber-100 px-4 py-2 text-center text-sm font-semibold text-amber-900"
    >
      POC / SIMULATION MODE — no camera, PLC or motor is connected. Commands shown are simulated.
    </div>
  );
}
