import type { AnalysisEvent } from "./client";
import type { WsEvent } from "./wsEvents";

/**
 * Narrow a permissive analysis-stream payload to one member of the generated
 * WebSocket union. Returns null when the event is a different type (or one the
 * union does not model yet), so callers can keep the `AnalysisEvent` fallback
 * for fields the union does not cover.
 */
export function asEvent<T extends WsEvent["type"]>(
  data: AnalysisEvent,
  type: T
): Extract<WsEvent, { type: T }> | null {
  return data.type === type
    ? (data as unknown as Extract<WsEvent, { type: T }>)
    : null;
}
