// Bodies of the engine's local API (engine/api/schemas.py). A test
// (tests/sdk/test_typescript_sdk.py) compares every interface's fields with the
// engine's schemas. Fields that hold a document's values are marked: keep them in
// memory, never in a log.

export type DocumentFormat = "text" | "csv" | "docx" | "xlsx" | "pdf" | "image";

export interface Health {
  status: string;
  version: string;
  offline: boolean;
  formats: DocumentFormat[];
  entity_types: string[];
  default_entity_types: string[];
  /** Where the storage key is kept: "keychain" (the system's), "file" (tests only). */
  key_store: string;
  /** Network attempts the engine's guard refused since it started, by kind
   * (connect, datagram, lookup). Expected empty. */
  network_attempts: Record<string, number>;
  /** Whether the operating system's sandbox closes the network for the engine. */
  sandboxed: boolean;
  /** The models outside the engine's packages (the model pack). Without `ner` the
   * engine refuses analysis (`model_missing`). */
  models: {
    /** XLM-R: Kazakh and Russian names. */
    ner: ModelState;
    ocr: ModelState;
    /** The OCR program is installed. */
    tesseract: boolean;
  };
}

export type ModelState = "verified" | "missing" | "damaged";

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
  | "saving_mapping"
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
  /** The mapping saved with this export, when one was asked for. */
  mapping_id: string | null;
}

export interface ProcessingWarning {
  code: string;
  message: string;
  count: number | null;
  pages: number[] | null;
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
  /** The full value when this is one piece of it and the rest is in the block next to it. */
  whole_text: string | null;
}

export interface BlockOrigin {
  page: number | null;
  /** The page it is about on, in a DOCX: that format has no exact ones. */
  about_page: number | null;
  part: string | null;
  sheet: string | null;
  cell: string | null;
  row: number | null;
  column: number | null;
  /** Rows and columns a merged cell takes, when more than one. */
  row_span: number | null;
  column_span: number | null;
  table: string | null;
  paragraph: number | null;
  field: string | null;
}

export interface Block {
  id: string;
  kind: string;
  /** The block's text: the document's own words. */
  text: string;
  origin: BlockOrigin;
}

export interface Decision {
  entity_id: string;
  status: ReviewStatus;
  replacement?: string | null;
  scope?: "one" | "everywhere";
}

export type WarningKind = "not_inspected" | "limited" | "attention" | "changed";

export interface ReportWarning {
  code: string;
  kind: WarningKind;
  message: string;
  count: number | null;
  pages: number[] | null;
  blocking: boolean;
}

export interface Verification {
  passed: boolean;
  readable: boolean;
  residual_by_type: Record<string, number>;
  kept_by_reviewer: number;
  unreviewed_by_type: Record<string, number>;
  /** Pages where something was left under an area painted over by hand. */
  areas_failed: number[];
}

/** The engine's report of an export: counts, codes and checksums only, no values, no file
 * name. `statement`: automatic detection is never complete. */
export interface DocumentReport {
  schema_version: number;
  engine_version: string;
  format: DocumentFormat;
  source_sha256: string;
  source_size: number;
  /** Set only when the output passed verification. */
  output_sha256: string | null;
  output_size: number | null;
  mode: "placeholder" | "blackout";
  pending_policy: "redact" | "fail";
  human_review: "none" | "partial" | "complete";
  allow_unsupported: boolean;
  refused: string | null;
  inspected: {
    blocks: number;
    blocks_by_kind: Record<string, number>;
    pages: number;
    sheets: number;
    parts: number;
  };
  found: {
    detections: number;
    by_type: Record<string, number>;
    by_method: Record<string, number>;
    by_status: Record<string, number>;
    by_place: Record<string, number>;
    overlapping: number;
  };
  replaced_by_type: Record<string, number>;
  approved: number;
  pending_redacted: number;
  suggestions_kept: number;
  rejected: number;
  /** Areas of pages painted over by hand. */
  areas: number;
  warnings: ReportWarning[];
  verification: Verification | null;
  statement: string;
}

/** A saved mapping: which original each placeholder stands for (the engine's encrypted
 * store). `name` is the document's file name, empty when the mapping cannot be read. */
export interface MappingInfo {
  id: string;
  name: string;
  created: string;
  expires: string;
  readable: boolean;
  placeholders: number;
}

/** A text with the originals put back. Holds original values: never logged or stored. */
export interface Restored {
  text: string;
  restored: number;
  unknown: string[];
  several_forms: number;
}

/** A page as shown: points for a PDF, pixels for an image. */
export interface PageSize {
  width: number;
  height: number;
}

/** One line of a value on a page: shares (0 to 1) of the page as shown, from its top left. */
export interface Place {
  page: number;
  x: number;
  y: number;
  width: number;
  height: number;
}

/** Characters `start` to `end` of a block (code points, as in `DetectedEntity`). */
export interface BlockSpan {
  block_id: string;
  start: number;
  end: number;
}

/** `pages` is empty for a format without pages. `places` is by detection id; a value
 * outside the page text (a comment, the title) has none. */
export interface Layout {
  pages: PageSize[];
  places: Record<string, Place[]>;
}

/** Characters `start` to `end` of a block's text (code points, as in `DetectedEntity`). */
export interface TextSpan {
  start: number;
  end: number;
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  strike?: boolean;
}

/** How a block looks; what is as usual is left out. */
export interface BlockFormat {
  /** 1 to 9. */
  heading?: number;
  align?: "left" | "center" | "right" | "justify";
  /** Points, from the left. */
  indent?: number;
  /** The number or bullet of a list item: it is not in the text. */
  label?: string;
  /** A cell with a colour behind it. */
  shaded?: boolean;
  spans?: TextSpan[];
}

/** A picture in the text of a DOCX. */
export interface TextPicture {
  origin: Partial<BlockOrigin>;
  /** The block it stands before; none: after the last one. */
  before?: string;
  /** The image part: blocks read from it with OCR have it as `origin.part`. */
  part?: string;
  /** Points. */
  width?: number;
  align?: BlockFormat["align"];
  /** Height to width. */
  ratio?: number;
  /** False: a format that cannot be shown. Taken as true when left out. */
  shown?: boolean;
}

/** `blocks` is by block id, only those that do not look as usual. */
export interface Formatting {
  blocks?: Record<string, BlockFormat>;
  pictures?: TextPicture[];
}

/** A picture of a page: it shows what the document says. `data` is base64. */
export interface PagePicture {
  media_type: string;
  data: string;
}

/** An area painted over by hand (a signature, a stamp): whatever is under it is removed.
 * `page` null: the same place on every page. Shares of the page, as in `Place`. */
export interface PageArea {
  id: string;
  page: number | null;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface DecisionsResult {
  changed: number;
}

export interface ManualEntityResult {
  added: number;
}

export interface DeletedResult {
  deleted: number;
}

export type Mode = "placeholder" | "blackout";
export type PendingPolicy = "redact" | "fail";
