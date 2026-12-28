// Errors of the SDK. The engine's codes are stable; its messages hold no path and no
// value, and neither do the SDK's own.
import type { Job } from "./types.ts";

/** An error of the engine or of talking to it. `code` is the engine's stable code (or
 * the SDK's own, for errors before an answer); `status` the HTTP status, if any. */
export class EngineError extends Error {
  readonly code: string;
  readonly status: number | null;

  constructor(code: string, message: string, status: number | null = null) {
    super(message);
    this.name = new.target.name;
    this.code = code;
    this.status = status;
  }
}

/** Nothing answers on the port (`engine_unreachable`), or the engine's address and
 * token cannot be had (`engine_unavailable`). */
export class EngineUnavailable extends EngineError {}

/** What listens on the port could not prove it holds the token: it may be another
 * program. The token was not sent. */
export class HandshakeFailed extends EngineError {}

/** The token file is missing, unsafe (others can read it, another user owns it, it is a
 * link) or damaged. */
export class TokenError extends EngineError {}

export class Unauthorized extends EngineError {}
/** Status 400 or 422. */
export class BadRequest extends EngineError {}
/** Status 403: outside the allowed folders, hidden, not readable or writable. */
export class PathNotAllowed extends EngineError {}
/** Status 404: no such file, document, detection, job, mapping or report. */
export class NotFound extends EngineError {}
/** Status 409: the output exists, the document is busy or not analyzed yet. */
export class Conflict extends EngineError {}

/** A job of the engine failed; `job` is its last state. */
export class JobFailed extends EngineError {
  readonly job: Job;

  constructor(job: Job) {
    super(job.error?.code ?? "job_failed", job.error?.message ?? "The job failed.");
    this.job = job;
  }
}

/** The document needed more time or memory to read than allowed. */
export class DocumentTooComplex extends JobFailed {}
export class AnalysisTooLong extends JobFailed {}
/** The file cannot be read, its format is not supported, or it is protected with a
 * password (`password_protected`). */
export class UnreadableDocument extends JobFailed {}
/** Refused before verification, e.g. content that cannot be inspected; see the report. */
export class ExportRefused extends JobFailed {}
/** Detections are not reviewed and the `fail` policy was asked for. */
export class PendingReview extends JobFailed {}
/** The output failed verification and was not written. */
export class VerificationFailed extends JobFailed {}
export class ModelMissing extends JobFailed {}

/** A job did not finish in time. It may still be running in the engine. */
export class JobTimeout extends EngineError {}

const BY_STATUS: Record<number, typeof EngineError> = {
  400: BadRequest,
  401: Unauthorized,
  403: PathNotAllowed,
  404: NotFound,
  409: Conflict,
  422: BadRequest,
};

const JOB_ERRORS: Record<string, typeof JobFailed> = {
  document_too_complex: DocumentTooComplex,
  analysis_too_long: AnalysisTooLong,
  unreadable_document: UnreadableDocument,
  unreadable_file: UnreadableDocument,
  password_protected: UnreadableDocument,
  export_refused: ExportRefused,
  pending_review: PendingReview,
  verification_failed: VerificationFailed,
  model_missing: ModelMissing,
};

export function errorFor(status: number, code: string, message: string): EngineError {
  const Kind = BY_STATUS[status] ?? EngineError;
  return new Kind(code, message, status);
}

export function jobError(job: Job): JobFailed {
  const Kind = JOB_ERRORS[job.error?.code ?? ""] ?? JobFailed;
  return new Kind(job);
}
