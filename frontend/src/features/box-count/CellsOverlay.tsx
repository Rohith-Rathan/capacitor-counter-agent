import type { BoxCell, CellStatus } from "../../api/client";

const COLOUR: Record<CellStatus, string> = {
  OK: "#16a34a",
  MISSING: "#dc2626",
  MISALIGNED: "#d97706",
  SIZE_ANOMALY: "#7c3aed",
  REVIEW: "#0284c7",
};
const LABEL: Record<CellStatus, string> = {
  OK: "OK",
  MISSING: "missing",
  MISALIGNED: "misaligned",
  SIZE_ANOMALY: "size anomaly",
  REVIEW: "review",
};

/** Draws one circle per grid cell (boxes normalised 0-1) over an image whose wrapper is exactly the image size.
 *  A missing cell is drawn at its nominal position, filled red. */
export function CellsOverlay({ cells }: { cells: BoxCell[] }) {
  return (
    <svg
      data-testid="cells-overlay"
      viewBox="0 0 1 1"
      preserveAspectRatio="none"
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 h-full w-full"
    >
      {cells.map(({ box: [x1, y1, x2, y2], status, row, col }) => (
        <ellipse
          key={`${row}-${col}`}
          data-status={status}
          cx={(x1 + x2) / 2}
          cy={(y1 + y2) / 2}
          rx={(x2 - x1) / 2}
          ry={(y2 - y1) / 2}
          fill={status === "OK" ? "none" : `${COLOUR[status]}40`}
          stroke={COLOUR[status]}
          strokeWidth={status === "OK" ? 2 : 3}
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </svg>
  );
}

export function CellsLegend() {
  return (
    <p className="text-xs text-slate-600">
      {(Object.keys(COLOUR) as CellStatus[]).map((s) => (
        <span key={s} className="mr-2">
          <span style={{ color: COLOUR[s] }}>■</span> {LABEL[s]}
        </span>
      ))}
    </p>
  );
}

export { LABEL as CELL_LABEL };
