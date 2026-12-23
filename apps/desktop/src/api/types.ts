// Bodies of the engine's API (engine/api/schemas.py).

export type DocumentFormat = "text" | "csv" | "docx" | "xlsx" | "pdf";

export interface Health {
  status: string;
  version: string;
  offline: boolean;
  formats: DocumentFormat[];
  entity_types: string[];
  default_entity_types: string[];
}

export interface ApiErrorBody {
  code: string;
  message: string;
}

export interface JobAccepted {
  job_id: string;
  document_id: string;
}

export type JobStatus = "queued" | "running" | "succeeded" | "failed";

/** The stages a job reports, in order (engine/api/service.py). */
export type JobStage =
  | "queued"
  | "starting"
  | "reading"
  | "loading_models"
  | "detecting"
  | "exporting"
  | "verifying"
  | "writing"
  | "done";

export interface Job {
  id: string;
  kind: "analyze" | "redact" | "process";
  status: JobStatus;
  stage: JobStage;
  document_id: string;
  error: ApiErrorBody | null;
  verified: boolean | null;
  written: boolean | null;
}

export interface ProcessingWarning {
  code: string;
  message: string;
  block_id: string | null;
  blocking: boolean;
}

export type DocumentStatus = "analyzing" | "ready" | "exporting" | "failed";

export interface DocumentView {
  id: string;
  name: string;
  status: DocumentStatus;
  format: DocumentFormat | null;
  size: number | null;
  entity_types: string[];
  found: Record<string, number>;
  pending: number;
  suggestions: number;
  warnings: ProcessingWarning[];
  has_report: boolean;
}
