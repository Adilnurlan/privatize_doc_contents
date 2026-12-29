// The review of one analysed document: its text, its detections, and decisions on them.
import { keepPreviousData, useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { client } from "./client";
import type { BlockSpan, Decision, Mode, PageArea } from "./types";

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

const changing = (documentId: string) => ["review", documentId];

/** Whether the engine has every change of the review, and the window its answer. */
export function useSettled(documentId: string): boolean {
  return useIsMutating({ mutationKey: changing(documentId) }) === 0;
}

/** Send decisions; returns how many detections changed. */
export function useDecide(documentId: string) {
  const refresh = useRefresh(documentId);
  return useMutation({
    mutationKey: changing(documentId),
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
    mutationKey: changing(documentId),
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

/** Where the places of a search are on the pages. The engine is asked by position; what is
 * looked for, `query`, stays in the window. */
export function useHitPlaces(documentId: string, query: string, spans: BlockSpan[], enabled: boolean) {
  return useQuery({
    queryKey: ["hit places", documentId, query],
    queryFn: () => client.document(documentId).placesOf(spans),
    enabled: enabled && spans.length > 0,
    staleTime: Infinity, // the text of an analysed document does not change
    gcTime: 20_000,
    retry: false,
  });
}

/** The page as the export would leave it. `revision` names the state of the review it
 * shows: another state, another picture. */
export interface After {
  mode: Mode;
  revision: number;
}

/** A picture of a page, before or `after`, as an address for `<img>`; kept for a short
 * while only. */
export function usePagePicture(
  documentId: string,
  page: number,
  width: number,
  after: After | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: ["page", documentId, page, width, after?.mode, after?.revision],
    queryFn: async () => {
      const picture = await client.document(documentId).page(page, width, after?.mode);
      return `data:${picture.media_type};base64,${picture.data}`;
    },
    enabled,
    staleTime: Infinity,
    gcTime: 20_000,
    placeholderData: keepPreviousData, // while a sharper or a newer one is drawn
    retry: false,
  });
}

/** How the text looks: headings, lists, bold text, and the pictures in it. */
export function useFormatting(documentId: string | null) {
  return useQuery({
    queryKey: ["formatting", documentId],
    queryFn: () => client.document(documentId!).formatting(),
    enabled: documentId !== null,
    staleTime: Infinity,
    retry: false,
  });
}

/** A picture in the text, as it is, or as the export would leave it (`after`, whose
 * `state` names what is hidden in it). Another state: another picture, and never the one
 * before it meanwhile, which may show what is now hidden. */
export function useTextPicture(
  documentId: string,
  number: number,
  after: { mode: Mode; state: string } | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: ["text picture", documentId, number, after?.mode, after?.state],
    queryFn: async () => {
      const picture = await client.document(documentId).picture(number, PICTURE, after?.mode);
      return `data:${picture.media_type};base64,${picture.data}`;
    },
    enabled,
    staleTime: Infinity,
    gcTime: 20_000,
    retry: false,
  });
}
const PICTURE = 920; // pixels: twice its greatest width in the window

// Small pictures are asked for one after another: the engine draws one page at a time,
// and the page being looked at should wait for one of them at most.
let line: Promise<unknown> = Promise.resolve();
const THUMBNAIL = 160; // pixels: sharp on a Retina screen

/** A small picture of a page as it is. */
export function useThumbnail(documentId: string, page: number, enabled: boolean) {
  return useQuery({
    queryKey: ["thumbnail", documentId, page],
    queryFn: ({ signal }) => {
      const drawn = line.then(async () => {
        signal.throwIfAborted(); // the document was closed meanwhile
        const picture = await client.document(documentId).page(page, THUMBNAIL);
        return `data:${picture.media_type};base64,${picture.data}`;
      });
      line = drawn.catch(() => undefined);
      return drawn;
    },
    enabled,
    staleTime: Infinity,
    gcTime: 20_000,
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
    mutationKey: changing(documentId),
    scope: { id: `areas ${documentId}` },
    mutationFn: (areas: PageArea[]) => client.document(documentId).setAreas(areas),
    onMutate: (areas) => {
      queries.setQueryData<PageArea[]>(key, areas);
    },
    // What the engine holds, not what the window wished for.
    onError: () => queries.invalidateQueries({ queryKey: key }),
  });
}
