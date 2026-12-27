// The review of one analysed document: its text, its detections, and decisions on them.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { client } from "./client";
import type { Decision, PageArea } from "./types";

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
  const queries = useQueryClient();
  const refresh = useRefresh(documentId);
  return useMutation({
    mutationFn: (body: { value: string; entity_type: string }) =>
      client.document(documentId).add(body.value, body.entity_type),
    onSettled: () =>
      Promise.all([refresh(), queries.invalidateQueries({ queryKey: ["layout", documentId] })]),
  });
}

/** The pages of a document and where its detections are on them; no pages for a DOCX. */
export function useLayout(documentId: string | null) {
  return useQuery({
    queryKey: ["layout", documentId],
    queryFn: () => client.document(documentId!).layout(),
    enabled: documentId !== null,
    staleTime: Infinity, // changed only by marking a value by hand, which asks again
    placeholderData: keepPreviousData,
    retry: false,
  });
}

/** A picture of a page, as an address for `<img>`; kept for a short while only. */
export function usePagePicture(documentId: string, page: number, width: number, enabled: boolean) {
  return useQuery({
    queryKey: ["page", documentId, page, width],
    queryFn: async () => {
      const picture = await client.document(documentId).page(page, width);
      return `data:${picture.media_type};base64,${picture.data}`;
    },
    enabled,
    staleTime: Infinity,
    gcTime: 20_000,
    placeholderData: keepPreviousData, // while a sharper one is drawn
    retry: false,
  });
}

export function useAreas(documentId: string | null) {
  return useQuery({
    queryKey: ["areas", documentId],
    queryFn: () => client.document(documentId!).areas(),
    enabled: documentId !== null,
    staleTime: Infinity,
    retry: false,
  });
}

/** Set the areas painted over by hand: shown at once, sent one change after another. */
export function useSetAreas(documentId: string) {
  const queries = useQueryClient();
  const key = ["areas", documentId];
  return useMutation({
    scope: { id: `areas ${documentId}` },
    mutationFn: (areas: PageArea[]) => client.document(documentId).setAreas(areas),
    onMutate: (areas) => {
      queries.setQueryData<PageArea[]>(key, areas);
    },
    // What the engine holds, not what the window wished for.
    onError: () => queries.invalidateQueries({ queryKey: key }),
  });
}
