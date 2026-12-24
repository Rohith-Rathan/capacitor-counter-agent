import { SimulationBanner } from "../components/SimulationBanner";
import { BoxCountCard } from "../features/box-count/BoxCountCard";
import { CapacitorCard } from "../features/capacitor/CapacitorCard";

export function Dashboard() {
  return (
    <div className="min-h-screen bg-slate-50">
      <SimulationBanner />
      <main className="mx-auto max-w-6xl p-4 sm:p-6">
        <h1 className="mb-1 text-2xl font-extrabold text-slate-900">Capacitor Inspection Dashboard</h1>
        <p className="mb-5 text-sm text-slate-600">
          Two independent inspections. Each card has its own image, result and simulated command.
        </p>
        <div className="grid gap-5 lg:grid-cols-2">
          <CapacitorCard />
          <BoxCountCard />
        </div>
      </main>
    </div>
  );
}
