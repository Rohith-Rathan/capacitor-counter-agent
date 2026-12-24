// Upload helpers shared by every inspection card. Convenience pre-checks only;
// the backend validates authoritatively.

export const MIME: Record<string, string> = {
  jpeg: "image/jpeg",
  png: "image/png",
  webp: "image/webp",
};

const DEFAULT_ACCEPT = "image/jpeg,image/png,image/webp";

export interface UploadConfig {
  allowed_formats: string[];
  max_upload_bytes: number;
}

/** Value for <input accept>; falls back to all supported types until config has loaded. */
export function acceptFor(config: UploadConfig | null): string {
  return config
    ? config.allowed_formats.map((f) => MIME[f]).filter(Boolean).join(",")
    : DEFAULT_ACCEPT;
}

/** Returns a user-facing problem, or null when the file looks acceptable. */
export function precheckFile(file: File, config: UploadConfig | null): string | null {
  if (!config) return null;
  const allowed = config.allowed_formats.map((f) => MIME[f]).filter(Boolean);
  if (file.type && allowed.length && !allowed.includes(file.type)) {
    return `Unsupported file type. Use ${config.allowed_formats.join(", ").toUpperCase()}.`;
  }
  if (file.size > config.max_upload_bytes) {
    return `File is too large (limit ${Math.round(config.max_upload_bytes / (1024 * 1024))} MB).`;
  }
  return null;
}

/** "270 ms" under a second, "7.5 s" above. */
export function formatMs(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}
