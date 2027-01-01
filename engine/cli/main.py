"""Command-line interface.

    privacy-engine doctor
    privacy-engine analyze  input.txt [-o input.txt.analysis]   # encrypted, 0600
    privacy-engine review   input.txt.analysis --input input.txt
    privacy-engine anonymize input.txt --analysis input.txt.analysis [-o out.txt] [--save-mapping]
    privacy-engine process  input.txt [-o out.txt] [--save-mapping]  # no review
    privacy-engine restore  MAPPING_ID [answer.txt] [-o restored.txt]  # originals put back
    privacy-engine mappings list | delete ID | delete-all --yes
    privacy-engine models pack FILE | install FILE   # the models that do not ship with the app
    privacy-engine serve    [--port 8765] [--allow-dir DIR]  # the local API, 127.0.0.1 only
    privacy-engine web      [--port 8766]            # the window in a browser, 127.0.0.1 only

``anonymize`` and ``process`` print a report (inspected, found, not inspected, changed,
verification); ``--report FILE`` also writes it as JSON, without any values.

``--save-mapping`` (placeholder mode only) keeps which original each placeholder stands
for in the encrypted local store, for ``restore`` of an AI's answer. It is never written
next to the output.

The format is detected from the file's content. Supported: see `privacy-engine doctor`.

Network access is blocked for the whole process before anything else runs.

Exit codes: 0 ok, 1 error, 2 export verification failed (nothing written),
3 detections still pending review (with --pending fail), 4 a required model is missing.
"""

from __future__ import annotations

import io
import logging
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from engine import __version__
from engine.offline import block_network
from engine.storage import DEFAULT_DAYS, MAX_DAYS

if TYPE_CHECKING:
    # Heavy imports stay lazy so that `--help` and `doctor` start instantly.
    from engine.config import EngineSettings
    from engine.core.anonymization.mapping import MappingEntry
    from engine.core.detection.analyzer import Analyzer
    from engine.core.detection.models import AnalysisResult
    from engine.core.document_ir.models import SourceLocation
    from engine.core.pipeline.documents import LoadedDocument
    from engine.core.pipeline.report import DocumentReport
    from engine.storage.mappings import MappingStore

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Local-first detection and removal of personal data in documents. Fully offline.",
)

EXIT_ERROR = 1
EXIT_VERIFICATION_FAILED = 2
EXIT_PENDING = 3
EXIT_MODEL_MISSING = 4


def _err(message: str) -> None:
    typer.echo(message, err=True)


@app.callback()
def _main(
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Log progress (never values).")
    ] = False,
) -> None:
    block_network()
    from engine.safe_logging import configure_logging

    configure_logging(logging.INFO if verbose else logging.WARNING)


def _settings(
    entities: str | None, threshold: float | None, allow_degraded: bool
) -> EngineSettings:
    from engine.config import EngineSettings
    from engine.core.detection.entity_types import BUILTIN_ENTITY_TYPES

    values: dict[str, object] = {"allow_degraded": allow_degraded}
    if entities:
        chosen = frozenset(e.strip().upper() for e in entities.split(",") if e.strip())
        unknown = chosen - BUILTIN_ENTITY_TYPES
        if unknown:
            raise typer.BadParameter(f"unknown entity type(s): {', '.join(sorted(unknown))}")
        values["entities"] = chosen
    if threshold is not None:
        values["score_threshold"] = threshold
    return EngineSettings.model_validate(values)


def _analyzer(settings: EngineSettings) -> Analyzer:
    from engine.core.detection.analyzer import Analyzer
    from engine.models.registry import ModelIntegrityError, ModelNotInstalledError

    try:
        return Analyzer(settings)
    except (ModelNotInstalledError, ModelIntegrityError) as error:
        _err(f"error: {error}")
        _err(
            "Run `privacy-engine doctor` for details, or pass --allow-degraded to continue "
            "without the missing model (a warning is recorded)."
        )
        raise typer.Exit(EXIT_MODEL_MISSING) from None


def _detect(settings: EngineSettings, loaded: LoadedDocument) -> AnalysisResult:
    from engine.core.detection.analyzer import AnalysisTooLong

    analyzer = _analyzer(settings)
    try:
        return analyzer.analyze(loaded.document)
    except AnalysisTooLong as error:
        _err(
            f"error: {error}. Split the document, or raise "
            "PRIVACY_ENGINE_DETECTION_SECONDS. Nothing was written."
        )
        raise typer.Exit(EXIT_ERROR) from None


def _read(path: Path) -> LoadedDocument:
    from engine.core.pipeline.documents import load_untrusted
    from engine.core.pipeline.files import read_source
    from engine.parsers.base import DocumentError

    try:
        return load_untrusted(read_source(path))
    except (OSError, DocumentError) as error:
        _err(f"error: cannot read {path.name}: {error}")
        raise typer.Exit(EXIT_ERROR) from None


def _read_analysis(path: Path) -> AnalysisResult:
    from pydantic import ValidationError

    from engine.core.pipeline.files import read_analysis
    from engine.storage.keys import KeyStoreUnavailable
    from engine.storage.sealed import SealedError

    try:
        return read_analysis(path)
    except (OSError, ValidationError, SealedError, KeyStoreUnavailable) as error:
        detail = "old or unknown format" if isinstance(error, ValidationError) else str(error)
        _err(f"error: cannot read analysis file {path.name} ({detail}). Run analyze again.")
        raise typer.Exit(EXIT_ERROR) from None


def _write_analysis(path: Path, analysis: AnalysisResult, overwrite: bool) -> None:
    from engine.core.pipeline.files import write_private
    from engine.storage.keys import KeyStoreUnavailable

    try:
        write_private(path, analysis, overwrite=overwrite)
    except FileExistsError:
        _err(f"error: {path} exists (use --force)")
        raise typer.Exit(EXIT_ERROR) from None
    except KeyStoreUnavailable as error:
        _err(f"error: the analysis file is encrypted, and {error}. Nothing was written.")
        raise typer.Exit(EXIT_ERROR) from None


def _store() -> MappingStore:
    from engine.storage.mappings import MappingStore

    return MappingStore()


def _where(location: SourceLocation) -> str:
    """Human-readable location: page, sheet and cell, part, field, line."""
    parts = []
    if location.page is not None:
        parts.append(f"page {location.page}")
    if location.sheet is not None:
        parts.append(f"sheet {location.sheet!r}")
    if location.cell is not None:
        parts.append(f"cell {location.cell}")
    if location.part is not None:
        parts.append(location.part)
    if location.paragraph is not None:
        parts.append(f"paragraph {location.paragraph}")
    if location.field is not None:
        parts.append(f"field {location.field}")
    # In structured formats the line counts inside the block: only worth showing past 1.
    if location.line is not None and (not parts or location.line > 1):
        parts.append(f"line {location.line}")
    return ", ".join(parts)


def _print_summary(analysis: AnalysisResult) -> None:
    by_type = Counter(e.entity_type for e in analysis.entities)
    by_status = Counter(e.status.value for e in analysis.entities)
    _err(
        f"detections: {len(analysis.entities)}  "
        + "  ".join(f"{t}={n}" for t, n in sorted(by_type.items()))
    )
    _err("review: " + "  ".join(f"{s}={n}" for s, n in sorted(by_status.items())))
    suggestions = sum(e.suggestion for e in analysis.entities)
    if suggestions:
        _err(f"model suggestions (kept unless approved): {suggestions}")
    conflicts = sum(e.conflict for e in analysis.entities)
    if conflicts:
        _err(f"overlapping detections to check: {conflicts}")
    for warning in analysis.warnings:
        _err(f"WARNING [{warning.code}]: {warning.message}")


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{k}={n}" for k, n in counts.items())


_REVIEW_TEXT = {
    "none": "none: every detection was replaced unreviewed",
    "partial": "partial: undecided detections were replaced unreviewed",
    "complete": "complete",
}
_SECTIONS = (
    ("not_inspected", "NOT INSPECTED (check these yourself):"),
    ("limited", "Detection limited:"),
    ("attention", "Worth a look:"),
    ("changed", "Changed by the export besides the replacements:"),
)


def _print_report(report: DocumentReport) -> None:
    from engine.core.pipeline.report import WarningKind

    inspected = report.inspected
    where = [
        f"{n} {name}"
        for n, name in (
            (inspected.pages, "page(s)"),
            (inspected.sheets, "sheet(s)"),
            (inspected.parts, "part(s)"),
        )
        if n
    ]
    _err(
        f"inspected: {inspected.blocks} text block(s) ({_counts(inspected.blocks_by_kind)})"
        + (f" in {', '.join(where)}" if where else "")
    )
    found = report.found
    _err(f"found: {found.detections} ({_counts(found.by_type)})")
    if found.by_place:
        _err(f"  where: {_counts(found.by_place)}")
    _err(f"human review: {_REVIEW_TEXT[report.human_review.value]}")
    if report.refused is None:
        _err(
            f"mode: {report.mode.value}, replaced: {sum(report.replaced_by_type.values())} "
            f"({_counts(report.replaced_by_type)})"
        )
        _err(
            f"approved: {report.approved}, pending redacted: {report.pending_redacted}, "
            f"rejected (kept): {report.rejected}"
            + (f", suggestions kept: {report.suggestions_kept}" if report.suggestions_kept else "")
        )
    v = report.verification
    if v is None:
        _err("verification: not run (nothing was exported)")
    elif not v.readable:
        _err("verification: FAILED (the output could not be read back)")
    elif v.passed:
        _err("verification: passed (no replaced value remains; no unreviewed identifiers)")
    else:
        _err("verification: FAILED")
        if v.residual_by_type:
            _err(f"  replaced values still present: {v.residual_by_type}")
        if v.unreviewed_by_type:
            _err(f"  identifiers nobody reviewed: {v.unreviewed_by_type}")
    for kind, title in _SECTIONS:
        warnings = report.warnings_of(WarningKind(kind))
        if warnings:
            _err(title)
            for warning in warnings:
                flag = " (blocks export)" if warning.blocking else ""
                _err(f"  WARNING [{warning.code}]{flag}: {warning.message}")
    _err(report.statement)


@app.command()
def doctor() -> None:
    """Check that every model is installed locally and the engine can run offline."""
    import platform

    from engine.formats import supported_formats
    from engine.models.registry import (
        KAZAKH_NER,
        SPACY_MODELS,
        ModelIntegrityError,
        ModelNotInstalledError,
        models_dir,
        spacy_model_version,
        verify_model_dir,
    )
    from engine.offline import is_network_blocked
    from engine.sandbox import process_sandboxed

    ok = True
    typer.echo(f"privacy-engine {__version__}, Python {platform.python_version()}")
    typer.echo(f"formats: {', '.join(f.value for f in supported_formats())}")
    typer.echo(f"network blocked in this process: {'yes' if is_network_blocked() else 'NO'}")
    # The guard above is Python's; the sandbox is the kernel's (scripts/verify_offline.sh).
    typer.echo(
        "operating-system network sandbox: "
        + (
            "yes"
            if process_sandboxed()
            else "no (see README: run under sandbox-exec)"
            if sys.platform == "darwin"
            else "no (this version has one on macOS only)"
        )
    )
    for language, spec in SPACY_MODELS.items():
        version = spacy_model_version(spec.package)
        ok &= version is not None
        state = version or "MISSING (uv sync)"
        typer.echo(f"spaCy {language.value}: {spec.package} {state}")
    path = models_dir() / KAZAKH_NER.directory
    try:
        manifest = verify_model_dir(path)
        typer.echo(
            f"Kazakh NER: {KAZAKH_NER.source_repo}@{str(manifest.get('revision'))[:12]} "
            f"(verified, {KAZAKH_NER.license})"
        )
    except ModelNotInstalledError:
        ok = False
        typer.echo(f"Kazakh NER: MISSING in {path} (scripts/download_models.py)")
    except ModelIntegrityError as error:
        ok = False
        typer.echo(f"Kazakh NER: CORRUPTED: {error}")
    from engine.ocr import ocr_status

    available, message = ocr_status()
    # OCR is optional: without it scanned pages and image files block export.
    typer.echo(
        f"OCR: {message}"
        if available
        else f"OCR: not available ({message}); scanned pages and image files block export"
    )
    typer.echo(f"model store: {models_dir()}")
    from engine.storage.keys import default_key_store

    # Only its kind: reading the keychain here could ask the user for permission.
    typer.echo(f"key store (mappings, analysis files): {default_key_store().name}")
    if not ok:
        raise typer.Exit(EXIT_MODEL_MISSING)
    typer.echo("ok")


@app.command()
def analyze(
    input: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Document to analyze")],
    output: Annotated[Path | None, typer.Option("-o", "--output", help="Analysis file")] = None,
    entities: Annotated[str | None, typer.Option(help="Comma-separated entity types")] = None,
    threshold: Annotated[float | None, typer.Option(min=0.0, max=1.0)] = None,
    allow_degraded: Annotated[bool, typer.Option(help="Continue if a model is missing")] = False,
    force: Annotated[bool, typer.Option(help="Overwrite the analysis file")] = False,
) -> None:
    """Detect sensitive data. Writes an analysis file for review: encrypted with the key
    in the system's keychain, owner-readable only."""
    from engine.core.pipeline.files import ANALYSIS_SUFFIX

    loaded = _read(input)
    analysis = _detect(_settings(entities, threshold, allow_degraded), loaded)
    analysis.warnings[:0] = loaded.warnings
    target = output or input.with_name(input.name + ANALYSIS_SUFFIX)
    _write_analysis(target, analysis, overwrite=force)
    _print_summary(analysis)
    _err(f"analysis written to {target}")
    _err(
        "It holds the original values, encrypted: it opens only for you on this computer. "
        "Delete it when done."
    )


_REVIEW_PROMPT = (
    "  [a]pprove / [r]eject{every}, a1 / r1 this one only, [e]dit replacement, [s]kip, [q]uit"
)
_REVIEW_CHOICES = ("a", "r", "a1", "r1", "e", "s", "q")


@app.command()
def review(
    analysis_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    input: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    show_all: Annotated[bool, typer.Option("--all", help="Also revisit decided items")] = False,
    add: Annotated[str | None, typer.Option(help="Mark every occurrence of this text")] = None,
    add_type: Annotated[str, typer.Option("--type", help="Entity type for --add")] = "PERSON",
    approve_type: Annotated[str | None, typer.Option(help="Approve all pending of a type")] = None,
    reject_type: Annotated[str | None, typer.Option(help="Reject all pending of a type")] = None,
    approve_text: Annotated[
        list[str] | None,
        typer.Option(help="Approve every pending detection of this text (repeatable)"),
    ] = None,
    reject_text: Annotated[
        list[str] | None,
        typer.Option(help="Reject every pending detection of this text (repeatable)"),
    ] = None,
) -> None:
    """Approve, reject or edit detections, and add missed values. Shows original text.

    A decision applies to every pending occurrence of the same value and type; a1 / r1
    decide one occurrence only.
    """
    from engine.core.detection.models import ReviewStatus
    from engine.core.pipeline.review import (
        add_manual_entity,
        occurrences,
        set_status,
        set_status_everywhere,
        set_status_where,
    )

    document = _read(input).document
    analysis = _read_analysis(analysis_file)
    try:
        analysis.check_against(document)
    except ValueError as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None

    def save() -> None:
        _write_analysis(analysis_file, analysis, overwrite=True)

    if add or approve_type or reject_type or approve_text or reject_text:
        if add:
            count = add_manual_entity(document, analysis, add, add_type.strip().upper())
            _err(f"added {count} occurrence(s) as {add_type.upper()}")
        if approve_type:
            n = set_status_where(analysis, ReviewStatus.APPROVED, entity_type=approve_type.upper())
            _err(f"approved {n} {approve_type.upper()}")
        if reject_type:
            n = set_status_where(analysis, ReviewStatus.REJECTED, entity_type=reject_type.upper())
            _err(f"rejected {n} {reject_type.upper()}")
        # Counts only: the values are the user's own input, but output may be logged.
        for text in approve_text or ():
            n = set_status_where(analysis, ReviewStatus.APPROVED, text=text)
            _err(f"approved {n} occurrence(s)" + ("" if n else " (no pending detection)"))
        for text in reject_text or ():
            n = set_status_where(analysis, ReviewStatus.REJECTED, text=text)
            _err(f"rejected {n} occurrence(s)" + ("" if n else " (no pending detection)"))
        save()
        _print_summary(analysis)
        return

    items = [e for e in analysis.entities if show_all or e.status is ReviewStatus.PENDING]
    if not items:
        _err("nothing to review")
        _print_summary(analysis)
        return
    decided: set[object] = set()  # decided in this session, also through another occurrence
    for index, entity in enumerate(items, 1):
        if entity.id in decided:
            continue
        block = document.block(entity.block_id)
        before = block.text[max(0, entity.start - 40) : entity.start].replace("\n", " ⏎ ")
        after = block.text[entity.end : entity.end + 40].replace("\n", " ⏎ ")
        same = occurrences(analysis, entity.id)
        typer.echo(
            f"\n[{index}/{len(items)}] {entity.entity_type}  score {entity.score:.2f}  "
            f"{entity.detection_method.value}  {entity.language.value}  "
            f"{_where(entity.location)}  {entity.status.value}  -> {entity.replacement}"
            + ("  (overlaps another detection)" if entity.conflict else "")
            + ("  (model suggestion: kept unless approved)" if entity.suggestion else "")
            + (f"  ({len(same)} pending occurrences)" if len(same) > 1 else "")
        )
        marked = typer.style(f"[{entity.original_text}]", bold=True, fg="red")
        typer.echo(f"  …{before}{marked}{after}…")
        every = f" all {len(same)}" if len(same) > 1 else ""
        choice = ""
        while choice not in _REVIEW_CHOICES:
            choice = typer.prompt(_REVIEW_PROMPT.format(every=every), default="a").strip()
        if choice == "q":
            break
        status = {"a": ReviewStatus.APPROVED, "r": ReviewStatus.REJECTED}.get(choice[:1])
        if choice in ("a", "r") and status is not None:
            set_status_everywhere(analysis, entity.id, status)
            decided.update(e.id for e in same)
        elif choice in ("a1", "r1") and status is not None:
            set_status(analysis, entity.id, status)
            decided.add(entity.id)
        elif choice == "e":
            new = typer.prompt("  replacement", default=entity.replacement)
            set_status_everywhere(analysis, entity.id, ReviewStatus.APPROVED, replacement=new)
            decided.update(e.id for e in same)
        save()  # after every decision, so nothing is lost on Ctrl+C
    save()
    _print_summary(analysis)


def _anonymize_and_write(
    loaded: LoadedDocument,
    analysis: AnalysisResult,
    output: Path,
    mode: str,
    pending: str,
    force: bool,
    allow_unsupported: bool = False,
    report_path: Path | None = None,
    keep_days: int | None = None,
) -> None:
    """``keep_days`` set: the mapping is saved (encrypted, locally) for that many days."""
    from engine.core.anonymization.models import (
        AnonymizationMode,
        AnonymizationReport,
        PendingPolicy,
        PendingReviewError,
    )
    from engine.core.pipeline.documents import export_document
    from engine.core.pipeline.files import write_output
    from engine.core.pipeline.report import build_document_report
    from engine.parsers.base import DocumentError

    chosen_mode, policy = AnonymizationMode(mode), PendingPolicy(pending)

    def report(
        export: AnonymizationReport | None = None,
        data: bytes | None = None,
        refused: str | None = None,
    ) -> None:
        built = build_document_report(
            loaded.document,
            len(loaded.source.data),
            analysis,
            chosen_mode,
            policy,
            export=export,
            output=data,
            allow_unsupported=allow_unsupported,
            refused=refused,
            parse_warnings=loaded.warnings,
        )
        _print_report(built)
        if report_path is not None:
            _write_report(report_path, built, force)

    try:
        outcome = export_document(
            loaded, analysis, chosen_mode, policy, allow_unsupported=allow_unsupported
        )
    except PendingReviewError as error:
        _err(f"error: {error}. Review them first, or use --pending redact.")
        raise typer.Exit(EXIT_PENDING) from None
    except DocumentError as error:
        report(refused=str(error))
        _err(f"error: cannot export {loaded.source.name}: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    passed = outcome.report.verification.passed
    report(outcome.report, outcome.data if passed else None)
    if not passed:
        _err("Output NOT written because verification failed.")
        raise typer.Exit(EXIT_VERIFICATION_FAILED)
    if output.exists() and not force:
        _err(f"error: {output} exists (use --force)")
        raise typer.Exit(EXIT_ERROR)
    saved = None
    if keep_days is not None:
        # Saved before the output is written: without a key store nothing is written.
        saved = _save_mapping(loaded.source.name, outcome.mapping, keep_days)
    try:
        write_output(output, outcome.data, overwrite=force)
    except (FileExistsError, OSError) as error:
        if saved is not None:
            store, mapping_id = saved
            store.delete(mapping_id)
        detail = "exists (use --force)" if isinstance(error, FileExistsError) else str(error)
        _err(f"error: {output} {detail}")
        raise typer.Exit(EXIT_ERROR) from None
    _err(f"anonymized {loaded.document.format.value} written to {output}")
    if saved is not None:
        _err(f"mapping saved (encrypted, on this computer only) for {keep_days} day(s); id:")
        typer.echo(saved[1])
        _err("Put the originals back into an AI's answer with: privacy-engine restore ID")


def _save_mapping(
    name: str, entries: tuple[MappingEntry, ...], days: int
) -> tuple[MappingStore, str]:
    from engine.storage.mappings import StoreUnavailable

    store = _store()
    try:
        return store, store.save(name, entries, days).id
    except StoreUnavailable as error:
        _err(f"error: the mapping cannot be saved: {error}. Nothing was written.")
        raise typer.Exit(EXIT_ERROR) from None


def _write_report(path: Path, report: DocumentReport, force: bool) -> None:
    from engine.core.pipeline.files import write_report

    try:
        write_report(path, report, overwrite=force)
    except FileExistsError:
        _err(f"error: {path} exists (use --force)")
        raise typer.Exit(EXIT_ERROR) from None
    except OSError as error:
        _err(f"error: cannot write the report: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    _err(f"report written to {path}")


def _default_output(input: Path, loaded: LoadedDocument) -> Path:
    suffix = input.suffix or loaded.handler.default_suffix
    return input.with_name(f"{input.stem}.anonymized{suffix}")


ModeOption = Annotated[str, typer.Option(help="placeholder | blackout")]
PendingOption = Annotated[str, typer.Option(help="redact (default) | fail")]
ReportOption = Annotated[
    Path | None,
    typer.Option(
        "--report",
        help="Also write a JSON report: what was inspected, found, not inspected, changed, "
        "and verification. Counts and warnings only, no values.",
    ),
]
SaveMappingOption = Annotated[
    bool,
    typer.Option(
        help="Keep which original each placeholder stands for, encrypted on this computer, "
        "to put the originals back into an AI's answer (restore). Placeholder mode only."
    ),
]
KeepDaysOption = Annotated[
    int,
    typer.Option(min=1, max=MAX_DAYS, help="How long a saved mapping is kept, in days"),
]


def _keep_days(save_mapping: bool, mode: str, days: int) -> int | None:
    if not save_mapping:
        return None
    if mode != "placeholder":
        raise typer.BadParameter(
            "only placeholders can be reversed, not a blackout", param_hint="--save-mapping"
        )
    return days


AllowUnsupportedOption = Annotated[
    bool,
    typer.Option(
        help="Export even if the document has content that cannot be inspected "
        "(embedded objects, macros). That content is kept unchanged."
    ),
]


@app.command()
def anonymize(
    input: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    analysis_file: Annotated[Path, typer.Option("--analysis", "-a", exists=True, dir_okay=False)],
    output: Annotated[Path | None, typer.Option("-o", "--output")] = None,
    mode: ModeOption = "placeholder",
    pending: PendingOption = "redact",
    force: Annotated[bool, typer.Option(help="Overwrite the output file")] = False,
    allow_unsupported: AllowUnsupportedOption = False,
    report: ReportOption = None,
    save_mapping: SaveMappingOption = False,
    keep_days: KeepDaysOption = DEFAULT_DAYS,
) -> None:
    """Replace reviewed detections and verify the result before writing it."""
    _check_choice(mode, ("placeholder", "blackout"), "--mode")
    _check_choice(pending, ("redact", "fail"), "--pending")
    days = _keep_days(save_mapping, mode, keep_days)
    loaded = _read(input)
    analysis = _read_analysis(analysis_file)
    try:
        analysis.check_against(loaded.document)
    except ValueError as error:
        _err(f"error: {error}. Run analyze again.")
        raise typer.Exit(EXIT_ERROR) from None
    target = output or _default_output(input, loaded)
    _anonymize_and_write(
        loaded, analysis, target, mode, pending, force, allow_unsupported, report, days
    )


@app.command()
def process(
    input: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    output: Annotated[Path | None, typer.Option("-o", "--output")] = None,
    mode: ModeOption = "placeholder",
    entities: Annotated[str | None, typer.Option(help="Comma-separated entity types")] = None,
    threshold: Annotated[float | None, typer.Option(min=0.0, max=1.0)] = None,
    allow_degraded: Annotated[bool, typer.Option(help="Continue if a model is missing")] = False,
    force: Annotated[bool, typer.Option(help="Overwrite the output file")] = False,
    allow_unsupported: AllowUnsupportedOption = False,
    report: ReportOption = None,
    save_mapping: SaveMappingOption = False,
    keep_days: KeepDaysOption = DEFAULT_DAYS,
) -> None:
    """Analyze and anonymize in one step, WITHOUT human review: every detection is replaced."""
    _check_choice(mode, ("placeholder", "blackout"), "--mode")
    days = _keep_days(save_mapping, mode, keep_days)
    loaded = _read(input)
    analysis = _detect(_settings(entities, threshold, allow_degraded), loaded)
    analysis.warnings[:0] = loaded.warnings
    _err("No human review in this mode: all detections are replaced, misses are possible.")
    target = output or _default_output(input, loaded)
    _anonymize_and_write(
        loaded, analysis, target, mode, "redact", force, allow_unsupported, report, days
    )


MAX_RESTORE_BYTES = 20 * 2**20


@app.command()
def restore(
    mapping_id: Annotated[str, typer.Argument(help="The id printed when the mapping was saved")],
    input: Annotated[
        Path | None,
        typer.Argument(exists=True, dir_okay=False, help="Text to restore (default: stdin)"),
    ] = None,
    output: Annotated[
        Path | None, typer.Option("-o", "--output", help="Write here (0600) instead of stdout")
    ] = None,
    force: Annotated[bool, typer.Option(help="Overwrite the output file")] = False,
) -> None:
    """Put the originals back into a text, such as an AI's answer about the anonymized
    document. The result holds the original values: keep it private."""
    from engine.core.anonymization.mapping import restore as restore_text
    from engine.core.pipeline.files import write_restored

    entries = _mapping_entries(mapping_id)
    data = (
        input.read_bytes()[: MAX_RESTORE_BYTES + 1]
        if input is not None
        else sys.stdin.buffer.read(MAX_RESTORE_BYTES + 1)
    )
    if len(data) > MAX_RESTORE_BYTES:
        _err(f"error: the text is larger than {MAX_RESTORE_BYTES // 2**20} MiB")
        raise typer.Exit(EXIT_ERROR)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        _err("error: the text is not UTF-8")
        raise typer.Exit(EXIT_ERROR) from None
    result = restore_text(text, entries)
    if output is None:
        typer.echo(result.text, nl=False)
    else:
        try:
            write_restored(output, result.text, overwrite=force)
        except FileExistsError:
            _err(f"error: {output} exists (use --force)")
            raise typer.Exit(EXIT_ERROR) from None
        except OSError as error:
            _err(f"error: cannot write {output}: {error.strerror}")
            raise typer.Exit(EXIT_ERROR) from None
        _err(f"restored text written to {output} (it holds the original values)")
    _err(f"restored: {result.restored} placeholder(s)")
    if result.unknown:
        # Placeholders are not values: printing them reveals nothing.
        _err(f"not in this mapping (left as they are): {', '.join(result.unknown)}")
    if result.several_forms:
        _err(
            f"{result.several_forms} placeholder(s) stood for a value written in several "
            "forms (such as declensions of a name): the first form was put back"
        )


def _mapping_entries(mapping_id: str) -> tuple[MappingEntry, ...]:
    from uuid import UUID

    from engine.storage.mappings import MappingNotFound, MappingUnreadable, StoreUnavailable

    try:
        UUID(mapping_id)
        return _store().entries(mapping_id)
    except (ValueError, MappingNotFound):
        _err("error: no such mapping (it may have expired). See: privacy-engine mappings list")
        raise typer.Exit(EXIT_ERROR) from None
    except MappingUnreadable:
        _err("error: the mapping cannot be read: the key that encrypted it is gone")
        raise typer.Exit(EXIT_ERROR) from None
    except StoreUnavailable as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None


mappings_app = typer.Typer(
    no_args_is_help=True,
    help="Saved mappings (encrypted, on this computer only): list and delete them.",
)
app.add_typer(mappings_app, name="mappings")


def _date(timestamp: int) -> str:
    from datetime import datetime

    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")


@mappings_app.command("list")
def mappings_list() -> None:
    """Saved mappings, newest first. Shows document names: they may name a person."""
    from engine.storage.mappings import StoreUnavailable

    try:
        infos = _store().list()
    except StoreUnavailable as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    if not infos:
        _err("no saved mappings")
    for info in infos:
        what = (
            f"{info.placeholders} placeholder(s)  {info.name}"
            if info.readable
            else "UNREADABLE (its key is gone): delete it"
        )
        typer.echo(f"{info.id}  saved {_date(info.created)}  expires {_date(info.expires)}  {what}")


@mappings_app.command("delete")
def mappings_delete(mapping_id: Annotated[str, typer.Argument()]) -> None:
    """Delete one mapping."""
    from uuid import UUID

    from engine.storage.mappings import StoreUnavailable

    try:
        UUID(mapping_id)
        deleted = _store().delete(mapping_id)
    except ValueError:
        deleted = False
    except StoreUnavailable as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    if not deleted:
        _err("error: no such mapping")
        raise typer.Exit(EXIT_ERROR)
    _err("deleted")


@mappings_app.command("delete-all")
def mappings_delete_all(
    yes: Annotated[bool, typer.Option("--yes", help="Confirm: this cannot be undone")] = False,
) -> None:
    """Delete every mapping and the storage key. Analysis files written before cannot be
    opened afterwards (run analyze again)."""
    from engine.storage.mappings import StoreUnavailable

    if not yes:
        _err("error: this deletes every mapping and the key; confirm with --yes")
        raise typer.Exit(EXIT_ERROR)
    try:
        count = _store().delete_all()
    except StoreUnavailable as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    _err(f"deleted {count} mapping(s) and the key")


models_app = typer.Typer(
    no_args_is_help=True,
    help="The models outside the application (Kazakh NER, OCR) as one checked file.",
)
app.add_typer(models_app, name="models")


@models_app.command("pack")
def models_pack(
    output: Annotated[Path, typer.Argument(help="The pack to write (a .tar file)")],
    force: Annotated[bool, typer.Option("--force", help="Overwrite the file")] = False,
) -> None:
    """Write this release's models from the model store into one file, for another
    computer. Refused when the store holds other models than this release's."""
    from engine.models.pack import PackError, make_pack

    if output.exists() and not force:
        _err(f"error: {output} exists (use --force to overwrite)")
        raise typer.Exit(EXIT_ERROR)
    try:
        size = make_pack(output)
    except (PackError, OSError) as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    _err(f"model pack written: {output} ({size / 1e6:.0f} MB)")


@models_app.command("install")
def models_install(
    pack: Annotated[Path, typer.Argument(help="A model pack (privacy-engine models pack)")],
) -> None:
    """Install a model pack into the model store. Every file must be this release's
    (its SHA-256 is fixed in the engine); otherwise nothing changes. A running engine
    uses the new models after it restarts."""
    from engine.models.pack import PackError, install_pack
    from engine.models.registry import models_dir

    try:
        installed = install_pack(pack)
    except (PackError, OSError) as error:
        _err(f"error: the models were not installed: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    _err(f"installed in {models_dir()}: {', '.join(installed)}")


@app.command()
def serve(
    port: Annotated[int, typer.Option(min=1, max=65535, help="Port on 127.0.0.1")] = 8765,
    allow_dir: Annotated[
        list[Path] | None,
        typer.Option(
            "--allow-dir",
            file_okay=False,
            help="A folder the API may read and write in (repeatable). Default: your home "
            "folder, without hidden folders and the application data folder.",
        ),
    ] = None,
    allow_origin: Annotated[
        list[str] | None,
        typer.Option(
            "--allow-origin",
            help="A browser origin allowed to call the API (repeatable), e.g. the "
            "desktop application's development server. Default: the Tauri origins.",
        ),
    ] = None,
    exit_with_stdin: Annotated[
        bool,
        typer.Option(
            help="Stop when standard input is closed: for a parent process (the desktop "
            "application) that holds it open while it runs."
        ),
    ] = False,
) -> None:
    """Run the local API on 127.0.0.1 (never on another address). Every request needs the
    token from the token file; nothing about documents is logged."""
    from engine.api.security import DEFAULT_ORIGINS, TokenFileError, check_origins, token_path
    from engine.api.server import serve as run

    try:
        origins = check_origins((*DEFAULT_ORIGINS, *(allow_origin or ())))
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--allow-origin") from None
    _err(
        f"local API on http://127.0.0.1:{port}/api/v1 (a new token in {token_path()} at each start)"
    )
    try:
        run(
            port=port,
            roots=allow_dir or None,
            origins=origins,
            exit_with=sys.stdin.buffer if exit_with_stdin else None,
        )
    except TokenFileError as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    except OSError as error:
        _err(f"error: cannot listen on 127.0.0.1:{port}: {error.strerror}")
        raise typer.Exit(EXIT_ERROR) from None


@app.command()
def web(
    port: Annotated[int, typer.Option(min=1, max=65535, help="Port on 127.0.0.1")] = 8766,
    browser: Annotated[
        bool, typer.Option(help="Open the browser, or only print the address.")
    ] = True,
    page: Annotated[
        Path | None,
        typer.Option(file_okay=False, help="Another folder with the built page.", hidden=True),
    ] = None,
) -> None:
    """Open the window in a browser on this computer, with an engine of its own. Files you
    choose there go to that engine only and stay in memory. Extensions of the browser can
    read the page: for real documents the application is the better choice."""
    from engine.cli.web import built_page, run_web
    from engine.paths import UnsafeFolderError

    page = page or built_page()
    if not (page / "index.html").is_file():
        _err(
            "error: the page for a browser is not built. With Node.js 22, in apps/desktop: "
            "npm install, then npm run build:web (README.md)"
        )
        raise typer.Exit(EXIT_ERROR)
    try:
        code = run_web(page=page.resolve(), port=port, open_browser=browser, say=_err)
    except UnsafeFolderError as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    raise typer.Exit(code)


@app.command("web-engine", hidden=True)
def web_engine(
    port: Annotated[int, typer.Option(min=1, max=65535)],
    page: Annotated[Path, typer.Option(file_okay=False)],
) -> None:
    """The engine of ``web``, which starts it: codes come on standard input, and its end
    stops the engine."""
    from engine.api.server import serve_web
    from engine.api.web import PageNotBuilt
    from engine.cli.web import READY

    def ready() -> None:
        sys.stdout.buffer.write(READY + b"\n")
        sys.stdout.buffer.flush()

    try:
        serve_web(page=page, control=sys.stdin.buffer, ready=ready, port=port)
    except PageNotBuilt as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    except OSError as error:
        _err(
            f"error: cannot listen on 127.0.0.1:{port}: {error.strerror}. If the window is "
            "open in another terminal, press Enter there; or choose another --port."
        )
        raise typer.Exit(EXIT_ERROR) from None


def _check_choice(value: str, choices: tuple[str, ...], name: str) -> None:
    if value not in choices:
        raise typer.BadParameter(f"{name} must be one of: {', '.join(choices)}")


def _utf8_output() -> None:
    """On Windows, output that goes to a file or another program has the system's old code
    page, which lacks the Kazakh letters: printing a name would stop the command."""
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(encoding="utf-8")


def main() -> None:
    _utf8_output()
    try:
        app()
    except KeyboardInterrupt:
        _err("interrupted")
        sys.exit(EXIT_ERROR)


if __name__ == "__main__":
    main()
