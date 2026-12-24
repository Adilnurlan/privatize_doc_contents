// Documents of this session. Nothing is stored by the window: the list lives in memory
// and the engine keeps the documents themselves (also only in memory).
import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "./client";
import type { DocumentReport, DocumentView, Job, JobAccepted } from "./types";

const POLL_MS = 500;

/**
 * Start analysing the file at `path` (absolute; the engine checks what it may read),
 * for `entities` (null: the engine's defaults).
 */
export function analyze(path: string, entities: string[] | null): Promise<JobAccepted> {
  return api<JobAccepted>("/analyze", {
    method: "POST",
    body: JSON.stringify(entities === null ? { path } : { path, entities }),
  });
}

export interface ExportOptions {
  output_path: string;
  mode: "placeholder" | "blackout";
  pending: "redact" | "fail";
  allow_unsupported: boolean;
  overwrite: boolean;
  /** Keep the mapping in the engine's encrypted store (placeholders only). */
  save_mapping: boolean;
  mapping_days: number;
}

/** Export a reviewed document: anonymize, verify, write only if verification passed. */
export function redact(documentId: string, options: ExportOptions): Promise<JobAccepted> {
  return api<JobAccepted>("/redact", {
    method: "POST",
    body: JSON.stringify({ document_id: documentId, ...options }),
  });
}

/** Forget a document in the engine; one the engine already forgot is fine. */
export async function removeDocument(id: string): Promise<void> {
  try {
    await api<void>(`/documents/${id}`, { method: "DELETE" });
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 404)) throw error;
  }
}

function finished(job: Job | undefined): boolean {
  return job?.status === "succeeded" || job?.status === "failed";
}

/** A job, polled until it has finished. */
export function useJob(id: string | null) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: () => api<Job>(`/jobs/${id}`),
    enabled: id !== null,
    refetchInterval: (query) => (finished(query.state.data) || query.state.error ? false : POLL_MS),
    retry: false,
  });
}

/** A document's state and counts, once `enabled` (its job has finished). */
export function useDocument(id: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["document", id],
    queryFn: () => api<DocumentView>(`/documents/${id}`),
    enabled: id !== null && enabled,
    retry: false,
  });
}

/** The report of the document's last export attempt (`attempt` names it), once there is one. */
export function useReport(documentId: string | null, attempt: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["report", documentId, attempt],
    queryFn: () => api<DocumentReport>(`/documents/${documentId}/report`),
    enabled: documentId !== null && enabled,
    retry: false,
  });
}
