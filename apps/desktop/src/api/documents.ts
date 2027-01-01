// Documents of this session. Nothing is stored by the window: the list lives in memory
// and the engine keeps the documents themselves (also only in memory).
import { useQuery } from "@tanstack/react-query";

import { inBrowser } from "../platform";
import { upload } from "./browser";
import { client } from "./client";
import { NotFound } from "./sdk";
import type { Job, JobAccepted } from "./types";

const POLL_MS = 500;

/** A file the person gave: its absolute path in the application (the engine checks what it
 * may read), the file itself in a browser. */
export type Source = string | File;

/** Start analysing a file, for `entities` (null: the engine's defaults). */
export function analyze(source: Source, entities: string[] | null): Promise<JobAccepted> {
  return typeof source === "string"
    ? client.startAnalyze(source, entities === null ? {} : { entities })
    : upload(source, entities);
}

export interface ExportOptions {
  /** In a browser only a name: the engine keeps the output until it is fetched. */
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
  if (inBrowser) {
    const { output_path: _name, overwrite: _overwrite, ...rest } = options;
    return client.call<JobAccepted>("POST", "/export", { document_id: documentId, ...rest });
  }
  return client.startRedact(documentId, options.output_path, {
    mode: options.mode,
    pending: options.pending,
    allowUnsupported: options.allow_unsupported,
    overwrite: options.overwrite,
    saveMapping: options.save_mapping,
    mappingDays: options.mapping_days,
  });
}

/** Forget a document in the engine; one the engine already forgot is fine. */
export async function removeDocument(id: string): Promise<void> {
  try {
    await client.document(id).remove();
  } catch (error) {
    if (!(error instanceof NotFound)) throw error;
  }
}

function finished(job: Job | undefined): boolean {
  return job?.status === "succeeded" || job?.status === "failed";
}

/** A job, polled until it has finished. */
export function useJob(id: string | null) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: () => client.job(id!),
    enabled: id !== null,
    refetchInterval: (query) => (finished(query.state.data) || query.state.error ? false : POLL_MS),
    retry: false,
  });
}

/** A document's state and counts, once `enabled` (its job has finished). */
export function useDocument(id: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["document", id],
    queryFn: () => client.document(id!).info(),
    enabled: id !== null && enabled,
    retry: false,
  });
}

/** The report of the document's last export attempt (`attempt` names it), once there is one. */
export function useReport(documentId: string | null, attempt: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["report", documentId, attempt],
    queryFn: () => client.document(documentId!).report(),
    enabled: documentId !== null && enabled,
    retry: false,
  });
}
