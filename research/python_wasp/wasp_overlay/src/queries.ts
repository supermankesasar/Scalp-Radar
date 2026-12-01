import { readFile, stat } from "node:fs/promises";
import { isAbsolute } from "node:path";
import type { GetPreview } from "wasp/server/operations";

export type Preview = {
  schema: string; status: string; source: string; exchange: string; symbol: string;
  timeframe: string; asof_ms: number; generated_ms: number; close_ms_exclusive: number;
  close: number; barCount: number; signalAvailable: boolean;
  indicators: { talib: Record<string, number | null>; legacy: Record<string, number | null>;
    delta: Record<string, number | null>; return1Pct: number };
};

export const getPreview: GetPreview<void, Preview> = async () => {
  const path = process.env.SCANNER_WASP_PREVIEW;
  if (!path || !isAbsolute(path)) throw new Error("Preview path not configured");
  const info = await stat(path);
  if (!info.isFile() || info.size > 128000) throw new Error("Invalid preview");
  const raw = await readFile(path, "utf8");
  if (raw.length > 128000) throw new Error("Invalid preview");
  const data = JSON.parse(raw);
  if (data.schema !== "python-wasp-preview-v1" || data.status !== "DIAGNOSTIC_ONLY"
      || data.signalAvailable !== false || !data.indicators?.talib
      || !Number.isFinite(data.asof_ms)) throw new Error("Invalid preview schema");
  return data as Preview;
};
