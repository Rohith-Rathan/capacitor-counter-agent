import { useState } from "react";
import type { CapacitorConfigView, CapacitorResult } from "../../api/client";
import { CommandPanel } from "../../components/CommandPanel";
import { ImageUpload } from "../../components/ImageUpload";
import { InspectionCard } from "../../components/InspectionCard";
import { ProcessingStages } from "../../components/ProcessingStages";
import { StatusBadge } from "../../components/StatusBadge";
import { useConfig } from "../../hooks/useConfig";
import { useInspection } from "../../hooks/useInspection";
import { acceptFor, formatMs, precheckFile } from "../../lib/upload";

const ENDPOINT = "/api/inspection/capacitor";
export function CapacitorCard() {
  const { config, error: configError } = useConfig<CapacitorConfigView>(
    `${ENDPOINT}/config`,
  );
  const { state, selectFile, analyse } =
    useInspection<CapacitorResult>(ENDPOINT);
  const [precheckError, setPrecheckError] = useState<string | null>(null);

  const accept = acceptFor(config);
  const pending = config !== null && !config.pipeline_ready;
  const analysing = state.phase === "analysing";
  const canAnalyse = !pending && !analysing && state.phase !== "idle";
  const previewUrl = state.phase === "idle" ? null : state.previewUrl;

  return (
    <>
      <div className="lg:order-1 [&>section]:h-full">
        <InspectionCard
          title="Capacitor Specification"
          description="Reads the printed MFD rating and checks it against the expected specification."
          loading={analysing}
        >
          <div className="rounded-md bg-slate-100 px-3 py-2 text-sm">
            <span className="font-medium text-slate-700">Expected MFD: </span>
            <span
              data-testid="expected-value"
              className="font-bold text-slate-900"
            >
              {config
                ? config.expected_value
                : configError
                  ? "unavailable"
                  : "…"}
            </span>
          </div>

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
              Capacitor inspection is pending: required integration not
              available ({config!.pending.join(", ")}). Results are not
              available until it is provided.
            </p>
          )}
          {config?.locator_mode === "ocr_only" && (
            <p className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900">
              Capacitor presence is not verified: no capacitor detector is
              installed, so the whole image is read for an MFD rating.
            </p>
          )}
          {config && !config.thresholds_calibrated && (
            <p className="text-xs text-slate-600">
              Thresholds not yet calibrated — confidence limits are provisional.
            </p>
          )}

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
            <img
              src={previewUrl}
              alt="Uploaded capacitor"
              className="max-h-72 w-full rounded-md border border-slate-200 object-contain"
            />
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
          heading="Capacitor Specification"
          className="lg:order-3"
        />
      )}
    </>
  );
}

function ResultPanel({ result }: { result: CapacitorResult }) {
  return (
    <div className="flex flex-col gap-3">
      <StatusBadge status={result.status} />
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
        <dt className="text-slate-600">Detected MFD</dt>
        <dd data-testid="detected-value" className="font-semibold">
          {result.detected_value ?? "Not detected"}
        </dd>
        <dt className="text-slate-600">Confidence (model score)</dt>
        <dd data-testid="confidence" className="font-semibold">
          {result.confidence === null
            ? "Not available"
            : result.confidence.toFixed(2)}
        </dd>
        <dt className="text-slate-600">Analysis time</dt>
        <dd data-testid="analysis-time" className="font-semibold">
          {formatMs(result.processing_ms)}
        </dd>
      </dl>
      <p data-testid="reason" className="text-sm text-slate-800">
        {result.reason}
      </p>
      {!result.capacitor_verified && (
        <p className="text-xs text-amber-900">
          Capacitor presence not verified for this result.
        </p>
      )}
      <CommandPanel command={result.motor_command} />
    </div>
  );
}
