// The review of one analysed document: its text, its detections, and decisions on them.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "./client";
import type { Block, Decision, DetectedEntity } from "./types";

/** At most this many decisions in one request (engine/api/schemas.py). */
const DECISIONS_PER_REQUEST = 10_000;

export function useEntities(documentId: string | null) {
  return useQuery({
    queryKey: ["entities", documentId],
    queryFn: async () =>
      (await api<{ entities: DetectedEntity[] }>(`/documents/${documentId}/entities`)).entities,
    enabled: documentId !== null,
    retry: false,
  });
}

export function useBlocks(documentId: string | null) {
  return useQuery({
    queryKey: ["blocks", documentId],
    queryFn: async () => (await api<{ blocks: Block[] }>(`/documents/${documentId}/blocks`)).blocks,
    enabled: documentId !== null,
    staleTime: Infinity, // the text of an analysed document does not change
    retry: false,
  });
}

function useRefresh(documentId: string) {
  const queries = useQueryClient();
  return () =>
    Promise.all([
      queries.invalidateQueries({ queryKey: ["entities", documentId] }),
      queries.invalidateQueries({ queryKey: ["document", documentId] }),
    ]);
}

/** Send decisions; returns how many detections changed. */
export function useDecide(documentId: string) {
  const refresh = useRefresh(documentId);
  return useMutation({
    mutationFn: async (decisions: Decision[]) => {
      let changed = 0;
      for (let i = 0; i < decisions.length; i += DECISIONS_PER_REQUEST) {
        const result = await api<{ changed: number }>(`/documents/${documentId}/decisions`, {
          method: "POST",
          body: JSON.stringify({ decisions: decisions.slice(i, i + DECISIONS_PER_REQUEST) }),
        });
        changed += result.changed;
      }
      return changed;
    },
    onSettled: refresh,
  });
}

/** Mark every occurrence of a value the detection missed; returns how many were found. */
export function useAddManual(documentId: string) {
  const refresh = useRefresh(documentId);
  return useMutation({
    mutationFn: async (body: { value: string; entity_type: string }) =>
      (
        await api<{ added: number }>(`/documents/${documentId}/manual`, {
          method: "POST",
          body: JSON.stringify(body),
        })
      ).added,
    onSettled: refresh,
  });
}
