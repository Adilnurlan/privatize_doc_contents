// Saved mappings (the engine's encrypted store, on this computer) and restoring a text.
// A restored text holds original values: it is returned to the caller, never cached.
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { MappingInfo, Restored } from "./types";

const KEY = ["mappings"] as const;

export function useMappings(enabled = true) {
  return useQuery({
    queryKey: KEY,
    queryFn: async () => (await api<{ mappings: MappingInfo[] }>("/mappings")).mappings,
    enabled,
    retry: false,
  });
}

/** Put the originals of mapping `id` back into `text`. */
export function restore(id: string, text: string): Promise<Restored> {
  return api<Restored>(`/mappings/${id}/restore`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function deleteMapping(id: string): Promise<void> {
  return api<void>(`/mappings/${id}`, { method: "DELETE" });
}

/** Every mapping and the storage key. */
export async function deleteAllMappings(): Promise<number> {
  return (await api<{ deleted: number }>("/mappings", { method: "DELETE" })).deleted;
}

/** Refresh the list after a change. */
export function useRefreshMappings(): () => Promise<void> {
  const queries = useQueryClient();
  return () => queries.invalidateQueries({ queryKey: KEY });
}
