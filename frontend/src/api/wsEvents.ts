// GENERATED FILE - do not edit by hand.
// Source: server/events.py - regenerate with:
//   python scripts/export_ws_events.py

export interface RunStarted {
  type: "run_started";
  run_id?: string;
  seq?: number;
  total: number;
}

export interface ExtractionProgress {
  type: "extraction_progress";
  run_id?: string;
  seq?: number;
  processed: number;
  total: number;
}

export interface AssetStarted {
  type: "asset_started";
  run_id?: string;
  seq?: number;
  name: string;
  path: string;
  index: number;
  total: number;
  kind: string;
}

export interface AssetAnalyzed {
  type: "asset_analyzed";
  run_id?: string;
  seq?: number;
  asset: Record<string, unknown>;
  index: number;
  total: number;
}

export interface AssetError {
  type: "asset_error";
  run_id?: string;
  seq?: number;
  name: string;
  path: string;
  error: string;
  index: number;
  total: number;
}

export interface Complete {
  type: "complete";
  run_id?: string;
  seq?: number;
  staged: Record<string, unknown>[];
  count: number;
  failed: number;
}

export interface Cancelled {
  type: "cancelled";
  run_id?: string;
  seq?: number;
  kept: number;
  total: number;
}

export interface Error {
  type: "error";
  run_id?: string;
  seq?: number;
  detail: string;
}

export interface ResyncRequired {
  type: "resync_required";
  run_id: string;
  seq?: number;
  latest_seq: number;
  run_status: string;
}

export type WsEvent =
  RunStarted
  | ExtractionProgress
  | AssetStarted
  | AssetAnalyzed
  | AssetError
  | Complete
  | Cancelled
  | Error
  | ResyncRequired;
