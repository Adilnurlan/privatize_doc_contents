"""The local API: FastAPI routes over :class:`engine.api.service.Engine`.

    GET    /api/v1/health
    POST   /api/v1/analyze                      -> job (a new document)
    POST   /api/v1/redact                       -> job (export a reviewed document)
    POST   /api/v1/process                      -> job (analyze and export, no review)
    GET    /api/v1/jobs/{id}
    GET    /api/v1/documents/{id}
    GET    /api/v1/documents/{id}/entities      detections, with their values
    GET    /api/v1/documents/{id}/blocks        the document's text, for a preview
    POST   /api/v1/documents/{id}/decisions     approve / reject / change replacements
    POST   /api/v1/documents/{id}/manual        add a value the detection missed
    GET    /api/v1/documents/{id}/layout        page sizes, and where detections are on them
    POST   /api/v1/documents/{id}/places        where pieces of the text are on the pages
    GET    /api/v1/documents/{id}/pages/{n}     a picture of a page, before or after the export
    GET    /api/v1/documents/{id}/formatting    headings, lists, bold ... and the pictures
    GET    /api/v1/documents/{id}/pictures/{n}  a picture in the text, before or after
    GET    /api/v1/documents/{id}/areas         areas of pages painted over by hand
    POST   /api/v1/documents/{id}/areas         all of them anew (undo: send the old ones)
    GET    /api/v1/documents/{id}/report        counts and warnings, no values
    DELETE /api/v1/documents/{id}
    GET    /api/v1/mappings                     saved mappings (encrypted store)
    POST   /api/v1/mappings/{id}/restore        the originals put back into a text
    DELETE /api/v1/mappings/{id}
    DELETE /api/v1/mappings                     every mapping, and the key

For a browser (``browser=True``, ADR 0043) ``analyze``, ``redact`` and ``process``, which
take paths, are not there. In their place:

    POST   /api/v1/upload                       -> job (a new document: its bytes)
    POST   /api/v1/export                       -> job (as redact, kept in memory)
    GET    /api/v1/documents/{id}/file          the output of that export

Every request passes :class:`engine.api.security.RequestGuard` first. Responses that
hold document content are ``Cache-Control: no-store``. FastAPI's own telemetry is off,
and there are no interactive docs (they load scripts from a CDN).
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import unquote
from uuid import UUID

from fastapi import FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.telemetry import TelemetryConfig
from starlette.concurrency import run_in_threadpool

from engine import __version__
from engine.api.errors import ApiError
from engine.api.schemas import (
    AnalyzeRequest,
    AreasRequest,
    AreasView,
    BlocksView,
    BlockView,
    DecisionsRequest,
    DecisionsResult,
    DeletedView,
    DocumentView,
    EntitiesView,
    ErrorView,
    ExportToMemoryRequest,
    HealthView,
    JobAccepted,
    JobView,
    LayoutView,
    ManualEntityRequest,
    ManualEntityResult,
    MappingsView,
    MappingView,
    ModelsView,
    PagePictureView,
    PageSizeView,
    PlacesRequest,
    PlacesView,
    PlaceView,
    ProcessRequest,
    RedactRequest,
    RestoreRequest,
    RestoreView,
    Scope,
    UploadOptions,
)
from engine.api.security import DEFAULT_ORIGINS, UPLOAD_PATH, PathPolicy, RequestGuard
from engine.api.service import DocumentState, DocumentStatus, Engine, ExportRequest, Job
from engine.config import EngineSettings
from engine.core.anonymization.mapping import restore as restore_text
from engine.core.anonymization.models import AnonymizationMode, PendingPolicy
from engine.core.detection.entity_types import BUILTIN_ENTITY_TYPES, DEFAULT_ENTITY_TYPES
from engine.core.detection.models import AnalysisResult, ReviewStatus
from engine.core.document_ir.formatting import Formatting
from engine.core.pipeline.documents import LoadedDocument, plan_export
from engine.core.pipeline.render import MAX_WIDTH, MIN_WIDTH
from engine.core.pipeline.report import DocumentReport
from engine.core.pipeline.review import add_manual_entity, set_status, set_status_everywhere
from engine.formats import supported_formats
from engine.models.registry import KAZAKH_NER, model_state, models_dir
from engine.ocr.images import ImageError
from engine.ocr.tesseract import MODEL_DIRECTORY, find_tesseract
from engine.offline import blocked_attempts, is_network_blocked
from engine.parsers.base import DocumentError, SourceFile
from engine.sandbox import process_sandboxed
from engine.storage.mappings import (
    MappingInfo,
    MappingNotFound,
    MappingUnreadable,
    StoreUnavailable,
)

__all__ = ["create_app"]

logger = logging.getLogger(__name__)

PREFIX = "/api/v1"
UPLOAD_HEADER = "x-document"
_NO_STORE = {"Cache-Control": "no-store"}
_TELEMETRY_OFF: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
    "exclude": lambda _scope: True,
}


def create_app(
    engine: Engine,
    *,
    token: str,
    port: int,
    paths: PathPolicy | None = None,
    origins: Iterable[str] = DEFAULT_ORIGINS,
    browser: bool = False,
) -> FastAPI:
    app = FastAPI(
        title="privacy-engine local API",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=f"{PREFIX}/openapi.json",
        telemetry=_TELEMETRY_OFF,
    )
    app.add_middleware(
        RequestGuard, token=token, port=port, origins=tuple(origins), uploads=browser
    )

    @app.exception_handler(ApiError)
    async def api_error(_request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(error.payload(), status_code=error.status, headers=_NO_STORE)

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, error: RequestValidationError) -> JSONResponse:
        # Where and what, never the input: it may be a path or a value.
        fields = [
            {"loc": [str(part) for part in item.get("loc", ())], "msg": item.get("msg", "")}
            for item in error.errors()
        ]
        payload = ApiError(422, "invalid_request", "The request is not valid.").payload()
        return JSONResponse({**payload, "fields": fields}, status_code=422, headers=_NO_STORE)

    @app.exception_handler(Exception)
    async def failed(_request: Request, error: Exception) -> JSONResponse:
        logger.error("request failed: %s", type(error).__name__)
        payload = ApiError(500, "internal_error", "The request failed.").payload()
        return JSONResponse(payload, status_code=500, headers=_NO_STORE)

    @app.get(f"{PREFIX}/health")
    def health() -> HealthView:
        return HealthView(
            status="ok",
            version=__version__,
            offline=is_network_blocked(),
            formats=supported_formats(),
            entity_types=sorted(BUILTIN_ENTITY_TYPES),
            default_entity_types=sorted(DEFAULT_ENTITY_TYPES),
            key_store=engine.mappings.key_store,
            network_attempts=blocked_attempts(),
            sandboxed=process_sandboxed(),
            models=ModelsView(
                ner=model_state(models_dir() / KAZAKH_NER.directory),
                ocr=model_state(models_dir() / MODEL_DIRECTORY),
                tesseract=find_tesseract() is not None,
            ),
        )

    if browser:
        _browser_routes(app, engine)
    else:
        _path_routes(app, engine, paths or PathPolicy())

    @app.get(f"{PREFIX}/mappings")
    def mappings(response: Response) -> MappingsView:
        response.headers.update(_NO_STORE)
        with _store_errors():
            return MappingsView(mappings=[_mapping_view(i) for i in engine.mappings.list()])

    @app.post(f"{PREFIX}/mappings/{{mapping_id}}/restore")
    def restore(mapping_id: UUID, body: RestoreRequest, response: Response) -> RestoreView:
        response.headers.update(_NO_STORE)
        with _store_errors():
            entries = engine.mappings.entries(str(mapping_id))
        result = restore_text(body.text, entries)
        return RestoreView(
            text=result.text,
            restored=result.restored,
            unknown=list(result.unknown),
            several_forms=result.several_forms,
        )

    @app.delete(f"{PREFIX}/mappings/{{mapping_id}}", status_code=204)
    def delete_mapping(mapping_id: UUID) -> Response:
        with _store_errors():
            if not engine.mappings.delete(str(mapping_id)):
                raise MappingNotFound(str(mapping_id))
        return Response(status_code=204)

    @app.delete(f"{PREFIX}/mappings")
    def delete_mappings() -> DeletedView:
        with _store_errors():
            return DeletedView(deleted=engine.mappings.delete_all())

    @app.get(f"{PREFIX}/jobs/{{job_id}}")
    def job(job_id: UUID) -> JobView:
        return _job_view(engine.job(job_id))

    @app.get(f"{PREFIX}/documents/{{document_id}}")
    def document(document_id: UUID, response: Response) -> DocumentView:
        response.headers.update(_NO_STORE)
        return _document_view(engine.document(document_id))

    @app.delete(f"{PREFIX}/documents/{{document_id}}", status_code=204)
    def remove(document_id: UUID) -> Response:
        engine.remove(document_id)
        return Response(status_code=204)

    @app.get(f"{PREFIX}/documents/{{document_id}}/entities")
    def entities(document_id: UUID, response: Response) -> EntitiesView:
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            analysis = _analysis(state)
            return EntitiesView(entities=[e.model_copy() for e in analysis.entities])

    @app.get(f"{PREFIX}/documents/{{document_id}}/blocks")
    def blocks(document_id: UUID, response: Response) -> BlocksView:
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            loaded, _ = _analyzed(state)
            return BlocksView(
                blocks=[
                    BlockView(id=b.id, kind=b.kind, text=b.text, origin=b.origin)
                    for b in loaded.document.blocks
                ]
            )

    @app.post(f"{PREFIX}/documents/{{document_id}}/decisions")
    def decisions(document_id: UUID, body: DecisionsRequest) -> DecisionsResult:
        state = engine.document(document_id)
        with state.lock:
            analysis = _editable(state)
            known = {e.id for e in analysis.entities}
            if any(d.entity_id not in known for d in body.decisions):
                raise ApiError(404, "entity_not_found", "No such detection in this document.")
            changed = 0
            for decision in body.decisions:
                if decision.scope is Scope.EVERYWHERE and decision.status is not (
                    ReviewStatus.PENDING
                ):
                    changed += set_status_everywhere(
                        analysis, decision.entity_id, decision.status, decision.replacement
                    )
                else:
                    set_status(analysis, decision.entity_id, decision.status, decision.replacement)
                    changed += 1
            state.changed()
            return DecisionsResult(changed=changed)

    @app.post(f"{PREFIX}/documents/{{document_id}}/manual")
    def manual(document_id: UUID, body: ManualEntityRequest) -> ManualEntityResult:
        state = engine.document(document_id)
        with state.lock:
            analysis = _editable(state)
            if body.entity_type not in analysis.entity_types:
                analysis.entity_types = sorted({*analysis.entity_types, body.entity_type})
            loaded, _ = _analyzed(state)
            try:
                added = add_manual_entity(loaded.document, analysis, body.value, body.entity_type)
            except ValueError:
                raise ApiError(400, "empty_value", "The value is empty.") from None
            state.changed()
            return ManualEntityResult(added=added)

    @app.get(f"{PREFIX}/documents/{{document_id}}/layout")
    def layout(document_id: UUID, response: Response) -> LayoutView:
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            loaded, analysis = _analyzed(state)
            if loaded.layout is None:
                return LayoutView(pages=[], places={})
            return LayoutView(
                pages=[PageSizeView(width=p.width, height=p.height) for p in loaded.layout.pages],
                places={
                    e.id: [
                        PlaceView(**place._asdict())
                        for place in loaded.layout.places(e.block_id, e.start, e.end)
                    ]
                    for e in analysis.entities
                },
            )

    @app.post(f"{PREFIX}/documents/{{document_id}}/places")
    def places(document_id: UUID, body: PlacesRequest, response: Response) -> PlacesView:
        """Asked about by position: what somebody searches for is not sent."""
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            loaded, _ = _analyzed(state)
        layout = loaded.layout  # the same for as long as the document is held
        return PlacesView(
            places=[
                []
                if layout is None
                else [
                    PlaceView(**place._asdict())
                    for place in layout.places(span.block_id, span.start, span.end)
                ]
                for span in body.spans
            ]
        )

    @app.get(f"{PREFIX}/documents/{{document_id}}/pages/{{number}}")
    def page(
        document_id: UUID,
        number: int,
        response: Response,
        width: Annotated[int, Query(ge=MIN_WIDTH, le=MAX_WIDTH)] = 1200,
        after: AnonymizationMode | None = None,
    ) -> PagePictureView:
        """``after``: the page as the export would leave it now, with this replacement."""
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            loaded, analysis = _analyzed(state)
            if not 1 <= number <= _page_count(loaded):
                raise ApiError(404, "page_not_found", "No such page in this document.")
            plan = None
            if after is not None:
                plan = plan_export(loaded, analysis, after)
        # Without the lock: decisions go on while a page is drawn.
        picture = engine.page_picture(document_id, loaded, number, width, plan)
        return PagePictureView(
            media_type="image/jpeg", data=base64.b64encode(picture).decode("ascii")
        )

    @app.get(f"{PREFIX}/documents/{{document_id}}/formatting", response_model_exclude_defaults=True)
    def formatting(document_id: UUID, response: Response) -> Formatting:
        """How the text looks (DOCX, XLSX); what is as usual is left out."""
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            return _formatting(state)

    @app.get(f"{PREFIX}/documents/{{document_id}}/pictures/{{number}}")
    def text_picture(
        document_id: UUID,
        number: int,
        response: Response,
        width: Annotated[int, Query(ge=MIN_WIDTH, le=MAX_WIDTH)] = 1200,
        after: AnonymizationMode | None = None,
    ) -> PagePictureView:
        """A picture in the text, by its place among those of ``formatting`` (from 1).
        ``after``: as the export would leave it now, with this replacement."""
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            loaded, analysis = _analyzed(state)
            pictures = _formatting(state).pictures
            if not 1 <= number <= len(pictures):
                raise ApiError(404, "picture_not_found", "No such picture in this document.")
            part = pictures[number - 1].part if pictures[number - 1].shown else None
            plan = None
            if after is not None:
                plan = plan_export(loaded, analysis, after)
        draw = loaded.handler.picture
        if part is None or draw is None:
            raise ApiError(422, "picture_not_drawn", "The picture cannot be drawn.")
        try:
            picture = draw(loaded.source, part, width, plan)
        except (DocumentError, ImageError, KeyError):
            raise ApiError(422, "picture_not_drawn", "The picture cannot be drawn.") from None
        return PagePictureView(
            media_type="image/jpeg", data=base64.b64encode(picture).decode("ascii")
        )

    @app.get(f"{PREFIX}/documents/{{document_id}}/areas")
    def areas(document_id: UUID, response: Response) -> AreasView:
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            return AreasView(areas=list(_analysis(state).areas))

    @app.post(f"{PREFIX}/documents/{{document_id}}/areas")
    def set_areas(document_id: UUID, body: AreasRequest, response: Response) -> AreasView:
        response.headers.update(_NO_STORE)
        state = engine.document(document_id)
        with state.lock:
            analysis = _editable(state)
            loaded, _ = _analyzed(state)
            count = _page_count(loaded)
            if body.areas and count == 0:
                raise ApiError(400, "no_pages", "The document has no pages to paint over.")
            if any(area.page is not None and area.page > count for area in body.areas):
                raise ApiError(404, "page_not_found", "No such page in this document.")
            if len({area.id for area in body.areas}) != len(body.areas):
                raise ApiError(400, "duplicate_area", "Two areas have the same id.")
            analysis.areas = list(body.areas)
            state.changed()
            return AreasView(areas=list(analysis.areas))

    @app.get(f"{PREFIX}/documents/{{document_id}}/report")
    def report(document_id: UUID) -> DocumentReport:
        state = engine.document(document_id)
        with state.lock:
            if state.report is None:
                raise ApiError(404, "report_not_found", "The document has no report yet.")
            return state.report

    return app


def _path_routes(app: FastAPI, engine: Engine, paths: PathPolicy) -> None:
    """Documents by their paths on this computer, as the policy allows."""

    @app.post(f"{PREFIX}/analyze", status_code=202)
    def analyze(body: AnalyzeRequest) -> JobAccepted:
        source = paths.input_file(body.path)
        return _accepted(engine.analyze(source, _settings(body)))

    @app.post(f"{PREFIX}/process", status_code=202)
    def process(body: ProcessRequest) -> JobAccepted:
        _check_mapping(body)
        source = paths.input_file(body.path)
        output = paths.output_file(body.output_path, source=source, overwrite=body.overwrite)
        export = ExportRequest(
            output,
            body.mode,
            PendingPolicy.REDACT,
            body.allow_unsupported,
            body.overwrite,
            body.save_mapping,
            body.mapping_days,
        )
        return _accepted(engine.process(source, _settings(body), export))

    @app.post(f"{PREFIX}/redact", status_code=202)
    def redact(body: RedactRequest) -> JobAccepted:
        _check_mapping(body)
        state = engine.document(body.document_id)
        output = paths.output_file(body.output_path, source=state.source, overwrite=body.overwrite)
        export = ExportRequest(
            output,
            body.mode,
            body.pending,
            body.allow_unsupported,
            body.overwrite,
            body.save_mapping,
            body.mapping_days,
        )
        return _accepted(engine.redact(state.id, export))


def _browser_routes(app: FastAPI, engine: Engine) -> None:
    """Documents sent by a browser and their outputs, in memory only (ADR 0043): a page
    can name no path, so it reads and writes nothing it was not given."""

    @app.post(UPLOAD_PATH, status_code=202)
    async def upload(request: Request) -> JobAccepted:
        options = _upload_options(request.headers.getlist(UPLOAD_HEADER))
        settings = _settings(options)
        data = await request.body()  # the guard limits it
        source = await run_in_threadpool(SourceFile, options.name, data)
        return _accepted(engine.analyze(source, settings))

    @app.post(f"{PREFIX}/export", status_code=202)
    def export(body: ExportToMemoryRequest) -> JobAccepted:
        _check_mapping(body)
        request = ExportRequest(
            None,
            body.mode,
            body.pending,
            body.allow_unsupported,
            False,
            body.save_mapping,
            body.mapping_days,
        )
        return _accepted(engine.redact(body.document_id, request))

    @app.get(f"{PREFIX}/documents/{{document_id}}/file")
    def output(document_id: UUID) -> Response:
        state = engine.document(document_id)
        with state.lock:
            data = state.output
        if data is None:
            raise ApiError(404, "output_not_found", "There is no output of this review.")
        return Response(
            data,
            media_type="application/octet-stream",
            headers={**_NO_STORE, "X-Content-Type-Options": "nosniff"},
        )


def _upload_options(headers: list[str]) -> UploadOptions:
    """The ``X-Document`` header: JSON, percent-encoded, as a header holds no Cyrillic."""
    try:
        (header,) = headers
        return UploadOptions.model_validate_json(unquote(header, errors="strict"))
    except ValueError:  # pydantic's is one; its text may hold the name
        raise ApiError(422, "invalid_request", "The request is not valid.") from None


def _check_mapping(body: ProcessRequest | RedactRequest | ExportToMemoryRequest) -> None:
    if body.save_mapping and body.mode is not AnonymizationMode.PLACEHOLDER:
        raise ApiError(
            400, "mapping_needs_placeholders", "Only placeholders can be reversed, not a blackout."
        )


@contextmanager
def _store_errors() -> Iterator[None]:
    try:
        yield
    except MappingNotFound:
        raise ApiError(404, "mapping_not_found", "No such mapping.") from None
    except MappingUnreadable:
        raise ApiError(
            409, "mapping_unreadable", "The mapping cannot be read: its key is gone."
        ) from None
    except StoreUnavailable:
        raise ApiError(
            503, "mapping_store_unavailable", "The system's keychain is not available."
        ) from None


def _mapping_view(info: MappingInfo) -> MappingView:
    return MappingView(
        id=UUID(info.id),
        name=info.name,
        created=datetime.fromtimestamp(info.created, UTC),
        expires=datetime.fromtimestamp(info.expires, UTC),
        readable=info.readable,
        placeholders=info.placeholders,
    )


def _settings(body: AnalyzeRequest | ProcessRequest | UploadOptions) -> EngineSettings:
    values: dict[str, object] = {"allow_degraded": body.allow_degraded}
    if body.entities is not None:
        unknown = set(body.entities) - BUILTIN_ENTITY_TYPES
        if unknown:
            raise ApiError(400, "unknown_entity_type", "An entity type is not known.")
        values["entities"] = frozenset(body.entities)
    if body.threshold is not None:
        values["score_threshold"] = body.threshold
    return EngineSettings.model_validate(values)


def _accepted(job: Job) -> JobAccepted:
    return JobAccepted(job_id=job.id, document_id=job.document_id)


def _job_view(job: Job) -> JobView:
    error = (
        ErrorView(code=job.error_code, message=job.error_message or "") if job.error_code else None
    )
    return JobView(
        id=job.id,
        kind=job.kind.value,
        status=job.status.value,
        stage=job.stage,
        document_id=job.document_id,
        error=error,
        verified=job.verified,
        written=job.written,
        mapping_id=job.mapping_id,
    )


def _analyzed(state: DocumentState) -> tuple[LoadedDocument, AnalysisResult]:
    if state.analysis is None or state.loaded is None:
        raise ApiError(409, "document_not_ready", "The document is not analyzed yet.")
    return state.loaded, state.analysis


def _formatting(state: DocumentState) -> Formatting:
    loaded, _ = _analyzed(state)
    if state.formatting is None:
        read = loaded.handler.formatting
        state.formatting = read(loaded.source) if read is not None else Formatting()
    return state.formatting


def _page_count(loaded: LoadedDocument) -> int:
    return 0 if loaded.layout is None else len(loaded.layout.pages)


def _analysis(state: DocumentState) -> AnalysisResult:
    return _analyzed(state)[1]


def _editable(state: DocumentState) -> AnalysisResult:
    if state.status is not DocumentStatus.READY:
        raise ApiError(409, "document_busy", "The document cannot be changed now.")
    return _analysis(state)


def _document_view(state: DocumentState) -> DocumentView:
    with state.lock:
        view = DocumentView(id=state.id, name=state.name, status=state.status.value)
        if state.loaded is not None:
            view.format = state.loaded.document.format
            view.size = len(state.loaded.source.data)
        if state.analysis is not None:
            entities = state.analysis.entities
            view.entity_types = list(state.analysis.entity_types)
            found: dict[str, int] = {}
            for entity in entities:
                found[entity.entity_type] = found.get(entity.entity_type, 0) + 1
            view.found = dict(sorted(found.items()))
            view.pending = sum(
                e.status is ReviewStatus.PENDING and not e.suggestion for e in entities
            )
            view.suggestions = sum(e.suggestion for e in entities)
            view.warnings = list(state.analysis.warnings)
        view.has_report = state.report is not None
        return view
