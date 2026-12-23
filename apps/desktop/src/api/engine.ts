import { useQuery } from "@tanstack/react-query";

import { ApiError, api, engineExitCode } from "./client";
import type { Health } from "./types";

export type EngineState =
  | { kind: "starting" }
  | { kind: "ready"; health: Health }
  | { kind: "stopped"; exitCode: number }
  | { kind: "unavailable"; message: string };

async function engineState(): Promise<EngineState> {
  try {
    return { kind: "ready", health: await api<Health>("/health") };
  } catch (error) {
    // The engine we started may have stopped (a port taken by another program, a
    // missing model folder); an engine started by hand on the port still answers above.
    const exitCode = await engineExitCode().catch(() => null);
    if (exitCode !== null) return { kind: "stopped", exitCode };
    if (error instanceof ApiError && error.code === "engine_unavailable") {
      return { kind: "unavailable", message: error.message };
    }
    return { kind: "starting" };
  }
}

/** The engine's state: polled every second while it starts, then every 15 seconds. */
export function useEngine(): EngineState {
  const { data } = useQuery({
    queryKey: ["engine"],
    queryFn: engineState,
    refetchInterval: (query) => (query.state.data?.kind === "ready" ? 15_000 : 1_000),
    retry: false,
  });
  return data ?? { kind: "starting" };
}
