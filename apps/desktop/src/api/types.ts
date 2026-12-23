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

export type ReviewStatus = "pending" | "approved" | "rejected";

export type DetectionMethod =
  | "pattern"
  | "pattern_validated"
  | "context"
  | "ner"
  | "propagated"
  | "manual";

export interface SourceLocation {
  block_id: string;
  line: number | null;
  column: number | null;
  page: number | null;
  part: string | null;
  sheet: string | null;
  cell: string | null;
  row: number | null;
  paragraph: number | null;
  field: string | null;
}

/** A detection. Holds the original value: it stays in this window, never in a log. */
export interface DetectedEntity {
  id: string;
  entity_type: string;
  original_text: string;
  block_id: string;
  start: number; // block-relative, in code points (not UTF-16 units)
  end: number;
  score: number;
  language: string;
  location: SourceLocation;
  detection_method: DetectionMethod;
  recognizer: string;
  suggested_replacement: string;
  status: ReviewStatus;
  replacement_override: string | null;
  conflict: boolean;
  suggestion: boolean;
}

export interface BlockOrigin {
  page: number | null;
  part: string | null;
  sheet: string | null;
  cell: string | null;
  row: number | null;
  column: number | null;
  table: string | null;
  paragraph: number | null;
}

export interface Block {
  id: string;
  kind: string;
  text: string;
  origin: BlockOrigin;
}

export interface Decision {
  entity_id: string;
  status: ReviewStatus;
  replacement?: string | null;
  scope?: "one" | "everywhere";
}
