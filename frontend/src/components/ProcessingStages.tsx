import { useId } from "react";
import type { StageCard } from "../api/client";

interface Props {
  stages: StageCard[];
  /** which inspection these cards belong to, shown in the section title */
  heading: string;
  /** grid placement, so each inspection's section lands on its own full-width row */
  className?: string;
}

/** "Image Processing": one card per pipeline step (picture, time, result, what to notice), three to a row. */
export function ProcessingStages({ stages, heading, className = "" }: Props) {
  const id = useId();
  if (stages.length === 0) return null;
  return (
    <section
      data-testid="processing-stages"
      aria-labelledby={id}
      className={`rounded-xl border border-slate-300 bg-white p-5 shadow-sm lg:col-span-2 ${className}`}
    >
      <h2 id={id} className="text-xl font-bold text-slate-900">
        Image Processing — {heading}
      </h2>
      <p className="mb-4 text-sm text-slate-600">
        What each step did to the uploaded image, and how long it took.
      </p>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {stages.map((s) => (
          <article
            key={s.step}
            data-testid={`stage-${s.step}`}
            className="flex flex-col gap-2 rounded-lg border border-slate-200 p-3"
          >
            <h3 className="font-bold text-slate-900">
              {s.step}. {s.title}
            </h3>
            <p className="text-xs text-slate-600">{s.detail}</p>
            {s.image ? (
              <img
                src={s.image}
                alt={`Result of step ${s.step}: ${s.title}`}
                className="w-full rounded border border-slate-200"
              />
            ) : (
              <div className="flex h-24 items-center justify-center rounded bg-slate-100 text-xs text-slate-500">
                Nothing to draw for this step
              </div>
            )}
            <p className="text-sm font-semibold text-slate-900">{s.headline}</p>
            <p className="text-xs text-slate-700">
              <span className="font-semibold">Time taken:</span> {s.time_ms} ms
            </p>
            <p className="text-xs text-slate-700">
              <span className="font-semibold">Observation:</span>{" "}
              {s.observation}
            </p>
          </article>
        ))}
      </div>
    </section>
  );
}
