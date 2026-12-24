import { useId, type ReactNode } from "react";

interface Props {
  title: string;
  description: string;
  loading?: boolean;
  children: ReactNode;
}

/** Presentational shell shared by every inspection card. Holds no state. */
export function InspectionCard({ title, description, loading, children }: Props) {
  const headingId = useId();
  return (
    <section
      aria-labelledby={headingId}
      aria-busy={loading ? "true" : "false"}
      className="flex flex-col gap-4 rounded-xl border border-slate-300 bg-white p-5 shadow-sm"
    >
      <header>
        <h2 id={headingId} className="text-xl font-bold text-slate-900">
          {title}
        </h2>
        <p className="text-sm text-slate-600">{description}</p>
      </header>
      {children}
    </section>
  );
}
