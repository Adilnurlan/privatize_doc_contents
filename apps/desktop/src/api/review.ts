// The review of one analysed document: its text, its detections, and decisions on them.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { client } from "./client";
import type { Decision } from "./types";

export function useEntities(documentId: string | null) {
  return useQuery({
    queryKey: ["entities", documentId],
    queryFn: () => client.document(documentId!).entities(),
    enabled: documentId !== null,
    retry: false,
  });
}

export function useBlocks(documentId: string | null) {
  return useQuery({
    queryKey: ["blocks", documentId],
    queryFn: () => client.document(documentId!).blocks(),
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
    // The SDK sends them in batches the engine accepts.
    mutationFn: (decisions: Decision[]) => client.document(documentId).decide(decisions),
    onSettled: refresh,
  });
}

/** Mark every occurrence of a value the detection missed; returns how many were found. */
export function useAddManual(documentId: string) {
  const refresh = useRefresh(documentId);
  return useMutation({
    mutationFn: (body: { value: string; entity_type: string }) =>
      client.document(documentId).add(body.value, body.entity_type),
    onSettled: refresh,
  });
}
