import { useQuery } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";

import { client, engineExitCode } from "./client";
import { EngineError } from "./sdk";
import type { Health } from "./types";

export type EngineState =
  | { kind: "starting" }
  | { kind: "ready"; health: Health }
  | { kind: "stopped"; exitCode: number }
  | { kind: "unavailable"; message: string };

async function engineState(): Promise<EngineState> {
  // While the engine this application started is not running, whatever listens on the
  // port proves itself again at each poll: another user's program may have taken it.
  const exitCode = await engineExitCode().catch(() => null);
  if (exitCode !== null) client.forget();
  try {
    return { kind: "ready", health: await client.health() };
  } catch (error) {
    // The engine we started may have stopped (a port taken by another program, a
    // missing model folder); an engine started by hand on the port still answers above.
    if (exitCode !== null) return { kind: "stopped", exitCode };
    if (error instanceof EngineError && error.code === "engine_unavailable") {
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

/**
 * Install a model pack with the engine's installer (the application runs it), which
 * then restarts the engine. The engine forgets this session's documents; its new token
 * is proved again before it is used.
 */
export async function installModels(path: string): Promise<string> {
  try {
    return await invoke<string>("install_models", { path });
  } finally {
    client.forget();
  }
}
