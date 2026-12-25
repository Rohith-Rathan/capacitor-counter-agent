import { useState } from "react";
import type {
  BoxCountConfigView,
  BoxCountResult,
  CellStatus,
  DetectorVerdict,
} from "../../api/client";
import { CommandPanel } from "../../components/CommandPanel";
import { ImageUpload } from "../../components/ImageUpload";
import { InspectionCard } from "../../components/InspectionCard";
import { StatusBadge } from "../../components/StatusBadge";
import { useConfig } from "../../hooks/useConfig";
import { useInspection } from "../../hooks/useInspection";
import { acceptFor, formatMs, precheckFile } from "../../lib/upload";
import { CELL_LABEL, CellsLegend, CellsOverlay } from "./CellsOverlay";
import { ProcessingStages } from "../../components/ProcessingStages";

const ENDPOINT = "/api/inspection/box-count";
const NOTE =
  "YOLO finds the capacitors; OpenCV removes the wires and counts only those with a white, round cap. Pass = exactly the expected number.";
const CELL_ORDER: CellStatus[] = [
  "OK",
  "MISSING",
  "MISALIGNED",
  "SIZE_ANOMALY",
  "REVIEW",
];

export function BoxCountCard() {
  const { config, error: configError } = useConfig<BoxCountConfigView>(
    `${ENDPOINT}/config`,
  );
  const { state, selectFile, analyse } =
    useInspection<BoxCountResult>(ENDPOINT);
  const [precheckError, setPrecheckError] = useState<string | null>(null);

  const accept = acceptFor(config);
  const pending = config !== null && !config.pipeline_ready;
  const analysing = state.phase === "analysing";
  // Stays enabled while the pipeline is pending so the backend's real 503 PIPELINE_PENDING is shown.
  const canAnalyse = !analysing && state.phase !== "idle";
  const previewUrl = state.phase === "idle" ? null : state.previewUrl;

  return (
    <>
      <div className="lg:order-2 [&>section]:h-full">
        <InspectionCard
          title="Packing Box Quantity"
          description="Counts the capacitors in the packing box and says whether there are fewer than, exactly, or more than expected."
          loading={analysing}
        >
          <div className="rounded-md bg-slate-100 px-3 py-2 text-sm">
            <span className="font-medium text-slate-700">Expected: </span>
            <span
              data-testid="box-expected-value"
              className="font-bold text-slate-900"
            >
              {config
                ? config.expected_value
                : configError
                  ? "unavailable"
                  : "…"}
            </span>
          </div>

          {config?.detector && (
            <p data-testid="box-detector" className="text-xs text-slate-600">
              Detector:{" "}
              {config.detector === "opencv"
                ? "OpenCV 5 × 10 cell grid (v1)"
                : "YOLO detection + OpenCV white-cap check (v2)"}
            </p>
          )}

          {configError && (
            <p role="alert" className="text-sm text-red-700">
              {configError}
            </p>
          )}
          {pending && (
            <p
              role="alert"
              className="rounded-md border border-amber-400 bg-amber-50 p-2 text-sm text-amber-900"
            >
              Box quantity inspection is pending: required integration not
              available ({config!.pending.join(", ")}). Results are not
              available until it is provided.
            </p>
          )}
          {config && !config.thresholds_calibrated && (
            <p className="text-xs text-slate-600">
              Thresholds not yet calibrated — limits are provisional.
            </p>
          )}
          <p className="text-xs text-slate-600">{NOTE}</p>

          <ImageUpload
            accept={accept}
            disabled={analysing}
            onSelect={(file) => {
              const problem = precheckFile(file, config);
              setPrecheckError(problem);
              if (!problem) selectFile(file);
            }}
          />
          {precheckError && (
            <p role="alert" className="text-sm text-red-700">
              {precheckError}
            </p>
          )}

          {previewUrl && (
            <div className="flex justify-center">
              <div className="relative max-w-full">
                <img
                  src={previewUrl}
                  alt="Uploaded packing box"
                  className="block max-h-72 max-w-full rounded-md border border-slate-200"
                />
                {state.phase === "result" && (
                  <CellsOverlay cells={state.result.cells} />
                )}
              </div>
            </div>
          )}
          {state.phase === "result" && state.result.cells.length > 0 && (
            <CellsLegend />
          )}

          <button
            type="button"
            onClick={() => void analyse()}
            disabled={!canAnalyse}
            className="rounded-md bg-sky-700 px-4 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {analysing ? "Analysing…" : "Analyse image"}
          </button>

          {analysing && (
            <p role="status" className="text-sm text-slate-600">
              Analysing the image…
            </p>
          )}

          {state.phase === "error" && (
            <div
              role="alert"
              className="rounded-md border-2 border-red-500 bg-red-50 p-3"
            >
              <div className="font-bold text-red-900">Inspection error</div>
              <p className="text-sm text-red-900">{state.error.message}</p>
            </div>
          )}

          {state.phase === "result" && <ResultPanel result={state.result} />}
        </InspectionCard>
      </div>
      {state.phase === "result" && (
        <ProcessingStages
          stages={state.result.stages ?? []}
          heading="Packing Box Quantity"
          className="lg:order-4"
        />
      )}
    </>
  );
}

function ResultPanel({ result }: { result: BoxCountResult }) {
  return (
    <div className="flex flex-col gap-3">
      <StatusBadge status={result.status} />
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
        <dt className="text-slate-600">Capacitors found</dt>
        <dd data-testid="box-detected-value" className="text-lg font-bold">
          {result.detected_count === null
            ? "Not available"
            : `${result.detected_count} of ${result.expected_count}`}
        </dd>
        <dt className="text-slate-600">Cells</dt>
        <dd data-testid="box-cell-counts" className="font-semibold">
          {result.cells.length === 0
            ? "Not available"
            : CELL_ORDER.map(
                (s) => `${CELL_LABEL[s]} ${result.cell_counts[s] ?? 0}`,
              ).join(" · ")}
        </dd>
        <dt className="text-slate-600">Analysis time</dt>
        <dd data-testid="analysis-time" className="font-semibold">
          {formatMs(result.processing_ms)}
        </dd>
      </dl>
      <p data-testid="box-reason" className="text-sm text-slate-800">
        {result.reason}
      </p>
      <VerdictTable verdicts={result.detector_verdicts ?? []} />
      <CommandPanel command={result.motor_command} />
    </div>
  );
}

const VERDICT_LABEL = {
  PASS: "PASS",
  FAIL: "FAIL",
  UNCERTAIN: "REVIEW",
} as const;
const DETECTOR_LABEL = { opencv: "OpenCV", yolo: "YOLO" } as const;

function VerdictTable({ verdicts }: { verdicts: DetectorVerdict[] }) {
  if (verdicts.length === 0) return null;
  return (
    <table data-testid="box-verdicts" className="w-full text-left text-sm">
      <caption className="pb-1 text-left text-xs font-semibold uppercase text-slate-600">
        Who said what
      </caption>
      <thead className="text-slate-600">
        <tr>
          <th className="pr-2">Detector</th>
          <th className="pr-2">Verdict</th>
          <th className="pr-2">Count</th>
          <th>Reason</th>
        </tr>
      </thead>
      <tbody>
        {verdicts.map((v) => (
          <tr key={v.detector} className="align-top">
            <td className="pr-2 font-semibold">{DETECTOR_LABEL[v.detector]}</td>
            <td className="pr-2 font-semibold">{VERDICT_LABEL[v.status]}</td>
            <td className="pr-2">{v.count ?? "–"}</td>
            <td>{v.reason}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
