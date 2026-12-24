"""Command-line interface.

    privacy-engine doctor
    privacy-engine analyze  input.txt [-o input.txt.analysis.json]
    privacy-engine review   input.txt.analysis.json --input input.txt
    privacy-engine anonymize input.txt --analysis input.txt.analysis.json [-o out.txt]
    privacy-engine process  input.txt [-o out.txt]          # analyze + anonymize, no review
    privacy-engine serve    [--port 8765] [--allow-dir DIR]  # the local API, 127.0.0.1 only

``anonymize`` and ``process`` print a report (inspected, found, not inspected, changed,
verification); ``--report FILE`` also writes it as JSON, without any values.

The format is detected from the file's content. Supported: see `privacy-engine doctor`.

Network access is blocked for the whole process before anything else runs.

Exit codes: 0 ok, 1 error, 2 export verification failed (nothing written),
3 detections still pending review (with --pending fail), 4 a required model is missing.
"""

from __future__ import annotations

import logging
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from engine import __version__
from engine.offline import block_network

if TYPE_CHECKING:
    # Heavy imports stay lazy so that `--help` and `doctor` start instantly.
    from engine.config import EngineSettings
    from engine.core.detection.analyzer import Analyzer
    from engine.core.detection.models import AnalysisResult
    from engine.core.document_ir.models import SourceLocation
    from engine.core.pipeline.documents import LoadedDocument
    from engine.core.pipeline.report import DocumentReport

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


def _read(path: Path) -> LoadedDocument:
    from engine.core.pipeline.documents import load_document
    from engine.core.pipeline.files import read_source
    from engine.parsers.base import DocumentError

    try:
        return load_document(read_source(path))
    except (OSError, DocumentError) as error:
        _err(f"error: cannot read {path.name}: {error}")
        raise typer.Exit(EXIT_ERROR) from None


def _read_analysis(path: Path) -> AnalysisResult:
    from pydantic import ValidationError

    from engine.core.pipeline.files import read_analysis

    try:
        return read_analysis(path)
    except (OSError, ValidationError) as error:
        detail = "old or unknown format" if isinstance(error, ValidationError) else str(error)
        _err(f"error: cannot read analysis file {path.name} ({detail}). Run analyze again.")
        raise typer.Exit(EXIT_ERROR) from None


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

    ok = True
    typer.echo(f"privacy-engine {__version__}, Python {platform.python_version()}")
    typer.echo(f"formats: {', '.join(f.value for f in supported_formats())}")
    typer.echo(f"network blocked in this process: {'yes' if is_network_blocked() else 'NO'}")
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
        typer.echo(f"Kazakh NER: MISSING in {path} (scripts/export_kazakh_ner.py)")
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
    """Detect sensitive data. Writes an analysis file for review (owner-readable only)."""
    from engine.core.pipeline.files import write_private

    loaded = _read(input)
    analysis = _analyzer(_settings(entities, threshold, allow_degraded)).analyze(loaded.document)
    analysis.warnings[:0] = loaded.warnings
    target = output or input.with_name(input.name + ".analysis.json")
    try:
        write_private(target, analysis, overwrite=force)
    except FileExistsError:
        _err(f"error: {target} exists (use --force)")
        raise typer.Exit(EXIT_ERROR) from None
    _print_summary(analysis)
    _err(f"analysis written to {target}")
    _err("It contains the original values: keep it private and delete it when done.")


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
    from engine.core.pipeline.files import write_private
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
        write_private(analysis_file, analysis, overwrite=True)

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
) -> None:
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
    try:
        write_output(output, outcome.data, overwrite=force)
    except FileExistsError:
        _err(f"error: {output} exists (use --force)")
        raise typer.Exit(EXIT_ERROR) from None
    _err(f"anonymized {loaded.document.format.value} written to {output}")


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
) -> None:
    """Replace reviewed detections and verify the result before writing it."""
    _check_choice(mode, ("placeholder", "blackout"), "--mode")
    _check_choice(pending, ("redact", "fail"), "--pending")
    loaded = _read(input)
    analysis = _read_analysis(analysis_file)
    try:
        analysis.check_against(loaded.document)
    except ValueError as error:
        _err(f"error: {error}. Run analyze again.")
        raise typer.Exit(EXIT_ERROR) from None
    target = output or _default_output(input, loaded)
    _anonymize_and_write(loaded, analysis, target, mode, pending, force, allow_unsupported, report)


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
) -> None:
    """Analyze and anonymize in one step, WITHOUT human review: every detection is replaced."""
    _check_choice(mode, ("placeholder", "blackout"), "--mode")
    loaded = _read(input)
    analysis = _analyzer(_settings(entities, threshold, allow_degraded)).analyze(loaded.document)
    analysis.warnings[:0] = loaded.warnings
    _err("No human review in this mode: all detections are replaced, misses are possible.")
    target = output or _default_output(input, loaded)
    _anonymize_and_write(loaded, analysis, target, mode, "redact", force, allow_unsupported, report)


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
    from engine.api.security import (
        DEFAULT_ORIGINS,
        TokenFileError,
        check_origins,
        load_or_create_token,
    )
    from engine.api.server import serve as run

    try:
        origins = check_origins((*DEFAULT_ORIGINS, *(allow_origin or ())))
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--allow-origin") from None
    try:
        _, token_file = load_or_create_token()
    except (TokenFileError, OSError) as error:
        _err(f"error: {error}")
        raise typer.Exit(EXIT_ERROR) from None
    _err(f"local API on http://127.0.0.1:{port}/api/v1 (token in {token_file})")
    try:
        run(
            port=port,
            roots=allow_dir or None,
            origins=origins,
            exit_with=sys.stdin.buffer if exit_with_stdin else None,
        )
    except OSError as error:
        _err(f"error: cannot listen on 127.0.0.1:{port}: {error.strerror}")
        raise typer.Exit(EXIT_ERROR) from None


def _check_choice(value: str, choices: tuple[str, ...], name: str) -> None:
    if value not in choices:
        raise typer.BadParameter(f"{name} must be one of: {', '.join(choices)}")


def main() -> None:
    try:
        app()
    except KeyboardInterrupt:
        _err("interrupted")
        sys.exit(EXIT_ERROR)


if __name__ == "__main__":
    main()
