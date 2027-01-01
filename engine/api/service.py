"""The local API's state and work: documents in memory, jobs on one worker thread.

Documents, their analyses (which hold original values) and reports live in this
process's memory only and are gone when it stops: nothing is written to disk but the
outputs a client asks for. A browser's documents come as bytes, and their outputs are
kept in memory too, for it to fetch (ADR 0043). At most ``max_documents`` are kept; the
oldest finished one is dropped to make room, and a client can drop one at any time.

Jobs run one at a time on a single worker thread: the NLP models are large and not
meant for concurrent use, and one document at a time keeps memory bounded. A job's
error is a code and a message without values or paths.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from uuid import UUID, uuid4

from engine.api.errors import ApiError
from engine.config import EngineSettings
from engine.core.anonymization.models import (
    AnonymizationMode,
    AnonymizationReport,
    PendingPolicy,
    PendingReviewError,
)
from engine.core.anonymization.plan import ReplacementPlan
from engine.core.detection.analyzer import AnalysisTooLong, Analyzer
from engine.core.detection.models import AnalysisResult
from engine.core.document_ir.formatting import Formatting
from engine.core.pipeline.documents import (
    DocumentTooComplex,
    LoadedDocument,
    export_document,
    load_untrusted,
)
from engine.core.pipeline.files import read_source, write_output
from engine.core.pipeline.render import PageNotDrawn, PageRenderer
from engine.core.pipeline.report import DocumentReport, build_document_report
from engine.models.registry import ModelIntegrityError, ModelNotInstalledError
from engine.parsers.base import DocumentError, PasswordProtectedError, SourceFile
from engine.storage.mappings import MappingStore, StoreUnavailable

__all__ = [
    "AnalyzerFactory",
    "DocumentState",
    "DocumentStatus",
    "Engine",
    "ExportRequest",
    "Job",
    "JobKind",
    "JobStatus",
]

logger = logging.getLogger(__name__)

AnalyzerFactory = Callable[[EngineSettings], Analyzer]


class JobKind(StrEnum):
    ANALYZE = "analyze"
    REDACT = "redact"
    PROCESS = "process"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DocumentStatus(StrEnum):
    ANALYZING = "analyzing"
    READY = "ready"  # analyzed, open for review
    EXPORTING = "exporting"
    FAILED = "failed"  # could not be read or analyzed


@dataclass
class Job:
    id: UUID
    kind: JobKind
    document_id: UUID
    status: JobStatus = JobStatus.QUEUED
    stage: str = "queued"
    error_code: str | None = None
    error_message: str | None = None
    # Of an export: whether verification passed, and the output was written (or kept for
    # the browser that asked for it).
    verified: bool | None = None
    written: bool | None = None
    mapping_id: UUID | None = None
    created: float = field(default_factory=time.time)
    finished: float | None = None


@dataclass(frozen=True)
class ExportRequest:
    output: Path | None  # None: kept in memory, for a browser to fetch
    mode: AnonymizationMode
    pending: PendingPolicy
    allow_unsupported: bool
    overwrite: bool
    save_mapping: bool = False
    mapping_days: int = 30


@dataclass
class DocumentState:
    id: UUID
    # The file, by its path, or what a browser sent (dropped once it is read).
    source: Path | None = field(repr=False)
    upload: SourceFile | None = field(repr=False)
    name: str = field(repr=False)
    settings: EngineSettings
    status: DocumentStatus = DocumentStatus.ANALYZING
    loaded: LoadedDocument | None = field(default=None, repr=False)
    analysis: AnalysisResult | None = field(default=None, repr=False)
    report: DocumentReport | None = None
    # The verified output of the last export without a path.
    output: bytes | None = field(default=None, repr=False)
    formatting: Formatting | None = field(default=None, repr=False)  # once asked for
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def changed(self) -> None:
        """The review changed: what was made of it before is out of date. Called with the
        lock held."""
        self.report = None
        self.output = None


class Engine:
    def __init__(
        self,
        analyzer_factory: AnalyzerFactory | None = None,
        *,
        executor: Executor | None = None,
        max_documents: int = 16,
        max_jobs: int = 200,
        mappings: MappingStore | None = None,
    ) -> None:
        self._factory = analyzer_factory or Analyzer
        self._executor = executor or ThreadPoolExecutor(1, thread_name_prefix="privacy-job")
        self._max_documents = max_documents
        self._max_jobs = max_jobs
        self._documents: OrderedDict[UUID, DocumentState] = OrderedDict()
        self._jobs: OrderedDict[UUID, Job] = OrderedDict()
        self._lock = threading.Lock()
        # One analyzer at a time: the models of another configuration are released.
        self._analyzer: tuple[str, Analyzer] | None = None
        self._analyzer_lock = threading.Lock()
        # The encrypted store; its key is read from the keychain only when a mapping is
        # saved or read.
        self.mappings = mappings or MappingStore()
        self._pages = PageRenderer()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._pages.close()

    # --- lookup -------------------------------------------------------------------

    def document(self, document_id: UUID) -> DocumentState:
        with self._lock:
            state = self._documents.get(document_id)
        if state is None:
            raise ApiError(404, "document_not_found", "No such document.")
        return state

    def job(self, job_id: UUID) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise ApiError(404, "job_not_found", "No such job.")
        return job

    def remove(self, document_id: UUID) -> None:
        state = self.document(document_id)
        with state.lock:
            if state.status in (DocumentStatus.ANALYZING, DocumentStatus.EXPORTING):
                raise ApiError(409, "document_busy", "The document is being processed.")
            with self._lock:
                self._documents.pop(document_id, None)
            self._pages.forget(document_id)

    def page_picture(
        self,
        document_id: UUID,
        loaded: LoadedDocument,
        page: int,
        width: int,
        after: ReplacementPlan | None = None,
    ) -> bytes:
        """A JPEG of a page as shown, drawn in a child process; with ``after``, as the
        export of that plan would leave it."""
        try:
            return self._pages.page(document_id, loaded.source, loaded.document, page, width, after)
        except PageNotDrawn:
            raise ApiError(422, "page_not_drawn", "The page cannot be drawn.") from None

    # --- jobs ---------------------------------------------------------------------

    def analyze(self, source: Path | SourceFile, settings: EngineSettings) -> Job:
        state = self._new_document(source, settings)
        job = self._new_job(JobKind.ANALYZE, state.id)
        self._executor.submit(self._run, job, lambda: self._analyze(job, state))
        return job

    def process(self, source: Path, settings: EngineSettings, export: ExportRequest) -> Job:
        state = self._new_document(source, settings)
        job = self._new_job(JobKind.PROCESS, state.id)

        def work() -> None:
            self._analyze(job, state)
            with state.lock:
                state.status = DocumentStatus.EXPORTING
            self._export(job, state, export)

        self._executor.submit(self._run, job, work)
        return job

    def redact(self, document_id: UUID, export: ExportRequest) -> Job:
        state = self.document(document_id)
        with state.lock:
            if state.status is not DocumentStatus.READY:
                raise ApiError(409, "document_not_ready", "The document is not ready for export.")
            state.status = DocumentStatus.EXPORTING
        job = self._new_job(JobKind.REDACT, state.id)
        self._executor.submit(self._run, job, lambda: self._export(job, state, export))
        return job

    def _run(self, job: Job, work: Callable[[], None]) -> None:
        job.status, job.stage = JobStatus.RUNNING, "starting"
        state = self._documents.get(job.document_id)
        try:
            work()
        except ApiError as error:
            job.error_code, job.error_message = error.code, error.message
            job.status = JobStatus.FAILED
        except Exception as error:  # never let a value reach the log or the client
            logger.error("job %s failed at %s: %s", job.id, job.stage, type(error).__name__)
            job.error_code, job.error_message = "internal_error", "The job failed."
            job.status = JobStatus.FAILED
        else:
            job.status = JobStatus.SUCCEEDED
        finally:
            job.stage = "done"
            job.finished = time.time()
            if state is not None:
                with state.lock:
                    if state.status is DocumentStatus.EXPORTING:
                        state.status = DocumentStatus.READY
                    elif state.status is DocumentStatus.ANALYZING:
                        state.status = DocumentStatus.FAILED

    def _analyze(self, job: Job, state: DocumentState) -> None:
        job.stage = "reading"
        given, state.upload = state.upload, None
        try:
            if given is None:
                assert state.source is not None  # noqa: S101 (one of the two is given)
                given = read_source(state.source)
            loaded = load_untrusted(given)
        except OSError:
            raise ApiError(400, "unreadable_file", "The file cannot be read.") from None
        except DocumentTooComplex:
            raise ApiError(
                422,
                "document_too_complex",
                "Reading the document went past the engine's limits on time or memory, or "
                "its reader stopped: it may be built to exhaust the computer. It was not "
                "processed.",
            ) from None
        except PasswordProtectedError:
            raise ApiError(
                422,
                "password_protected",
                "The document is protected with a password. Save a copy without it.",
            ) from None
        except DocumentError:
            raise ApiError(
                422, "unreadable_document", "The document cannot be read or is not supported."
            ) from None
        job.stage = "loading_models"
        analyzer = self._analyzer_for(state.settings)
        job.stage = "detecting"
        try:
            analysis = analyzer.analyze(loaded.document)
        except AnalysisTooLong:
            raise ApiError(
                422,
                "analysis_too_long",
                "Detection went past the engine's time limit for one document. Split the "
                "document, or raise PRIVACY_ENGINE_DETECTION_SECONDS.",
            ) from None
        analysis.warnings[:0] = loaded.warnings
        with state.lock:
            state.loaded, state.analysis = loaded, analysis
            state.status = DocumentStatus.READY

    def _export(self, job: Job, state: DocumentState, export: ExportRequest) -> None:
        job.stage = "exporting"
        with state.lock:
            loaded, analysis = state.loaded, state.analysis
            if loaded is None or analysis is None:
                raise ApiError(409, "document_not_ready", "The document is not analyzed.")
            state.output = None  # of an export before this one
            # Decisions made while the export runs do not change it halfway.
            snapshot = analysis.model_copy(deep=True)

        def report(
            outcome: AnonymizationReport | None = None,
            data: bytes | None = None,
            refused: str | None = None,
        ) -> DocumentReport:
            built = build_document_report(
                loaded.document,
                len(loaded.source.data),
                snapshot,
                export.mode,
                export.pending,
                export=outcome,
                output=data,
                allow_unsupported=export.allow_unsupported,
                refused=refused,
                parse_warnings=loaded.warnings,
            )
            with state.lock:
                state.report = built
            return built

        try:
            result = export_document(
                loaded,
                snapshot,
                export.mode,
                export.pending,
                allow_unsupported=export.allow_unsupported,
            )
        except PendingReviewError as error:
            raise ApiError(
                409, "pending_review", f"{error.count} detection(s) are not reviewed yet."
            ) from None
        except DocumentError as error:
            report(refused=str(error))
            raise ApiError(
                422, "export_refused", "The export was refused: see the document's report."
            ) from None
        job.stage = "verifying"
        passed = result.report.verification.passed
        job.verified = passed
        report(result.report, result.data if passed else None)
        if not passed:
            job.written = False
            raise ApiError(
                422, "verification_failed", "Export verification failed: nothing was written."
            )
        saved = None
        if export.save_mapping:
            # Before the output: an export asked to be reversible is written only if it is.
            job.stage = "saving_mapping"
            try:
                saved = self.mappings.save(state.name, result.mapping, export.mapping_days)
            except StoreUnavailable:
                job.written = False
                raise ApiError(
                    503,
                    "mapping_store_unavailable",
                    "The mapping cannot be saved: the system's keychain is not available. "
                    "Nothing was written.",
                ) from None
        job.stage = "writing"
        try:
            if export.output is None:
                with state.lock:
                    state.output = result.data
            else:
                write_output(export.output, result.data, overwrite=export.overwrite)
        except (FileExistsError, OSError) as error:
            job.written = False
            if saved is not None:
                self.mappings.delete(saved.id)
            if isinstance(error, FileExistsError):
                raise ApiError(409, "output_exists", "The output file exists.") from None
            raise ApiError(500, "write_failed", "The output could not be written.") from None
        job.written = True
        if saved is not None:
            job.mapping_id = UUID(saved.id)

    def _analyzer_for(self, settings: EngineSettings) -> Analyzer:
        key = settings.model_dump_json()
        with self._analyzer_lock:
            if self._analyzer is not None and self._analyzer[0] == key:
                return self._analyzer[1]
            self._analyzer = None
            try:
                analyzer = self._factory(settings)
            except (ModelNotInstalledError, ModelIntegrityError):
                raise ApiError(
                    503,
                    "model_missing",
                    "A required model is missing or damaged: run `privacy-engine doctor`.",
                ) from None
            self._analyzer = (key, analyzer)
            return analyzer

    # --- bookkeeping --------------------------------------------------------------

    def _new_document(self, source: Path | SourceFile, settings: EngineSettings) -> DocumentState:
        if isinstance(source, SourceFile):
            state = DocumentState(uuid4(), None, source, source.name, settings)
        else:
            state = DocumentState(uuid4(), source, None, source.name, settings)
        with self._lock:
            while len(self._documents) >= self._max_documents:
                idle = next(
                    (
                        key
                        for key, other in self._documents.items()
                        if other.status in (DocumentStatus.READY, DocumentStatus.FAILED)
                    ),
                    None,
                )
                if idle is None:
                    raise ApiError(429, "too_many_documents", "Too many documents are open.")
                del self._documents[idle]
                self._pages.forget(idle)
            self._documents[state.id] = state
        return state

    def _new_job(self, kind: JobKind, document_id: UUID) -> Job:
        job = Job(uuid4(), kind, document_id)
        with self._lock:
            while len(self._jobs) >= self._max_jobs:
                done = next(
                    (k for k, j in self._jobs.items() if j.finished is not None),
                    None,
                )
                if done is None:
                    raise ApiError(429, "too_many_jobs", "Too many jobs are waiting.")
                del self._jobs[done]
            self._jobs[job.id] = job
        return job
