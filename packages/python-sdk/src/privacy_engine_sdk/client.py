"""The client of the privacy engine's local API.

The engine must be running: the desktop application starts it, or
``privacy-engine serve``. Documents never pass through the SDK: the engine reads and
writes files by path, on this computer, in the folders it allows (by default the
user's home folder, without hidden folders).

Before the token is sent anywhere, the engine proves it holds it (``/handshake``, an
HMAC of a random nonce): another program listening on the port gets nothing. When the
engine restarts it makes a new token; the client reads it again and repeats the proof.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from privacy_engine_sdk._http import Http
from privacy_engine_sdk._token import read_token
from privacy_engine_sdk.errors import (
    EngineUnavailable,
    HandshakeFailed,
    JobTimeout,
    TokenError,
    Unauthorized,
    job_error,
)
from privacy_engine_sdk.models import (
    Block,
    Decision,
    DocumentInfo,
    Entity,
    ExportResult,
    Formatting,
    Health,
    Job,
    Mode,
    PageArea,
    PageSize,
    Pending,
    Place,
    Report,
    Restored,
    Review,
    SavedMapping,
    Scope,
)

__all__ = ["DEFAULT_PORT", "Client", "Document"]

DEFAULT_PORT = 8765
_PROOF_CONTEXT = b"privacy-engine handshake v1\n"
_POLL_SECONDS = 0.1
_POLL_MAX_SECONDS = 1.0

PathLike = str | os.PathLike[str]


def server_proof(token: str, nonce: str) -> str:
    """What an engine holding ``token`` answers for ``nonce``."""
    return hmac.new(token.encode(), _PROOF_CONTEXT + nonce.encode(), hashlib.sha256).hexdigest()


def _path(path: PathLike) -> str:
    """An absolute path, as the engine wants it."""
    return os.path.abspath(os.path.expanduser(os.fspath(path)))


class Client:
    """A connection to the engine on ``127.0.0.1:port``.

    ``token``: give it to skip the token file (for an engine started with its own data
    folder, pass ``home`` instead). ``timeout``: seconds for one request; waiting for a
    job has its own limit.
    """

    def __init__(
        self,
        port: int = DEFAULT_PORT,
        *,
        token: str | None = None,
        home: PathLike | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._http = Http(port, timeout)
        self._given_token = token
        self._home = Path(_path(home)) if home is not None else None
        self._token: str | None = None
        self._lock = threading.Lock()

    def __repr__(self) -> str:  # never the token
        return f"Client(port={self._http.port})"

    # --- connection ------------------------------------------------------------------

    def connect(self) -> None:
        """Read the token and have the engine prove it holds it. Called by the first
        request; call it yourself to fail early."""
        with self._lock:
            self._token = None
            token = self._given_token or read_token(self._home)
            self._handshake(token)
            self._token = token

    def wait_ready(self, timeout: float = 60.0) -> Health:
        """Wait for an engine that is starting: it answers, has written its new token
        and proves it holds it."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                self.connect()
                return self.health()
            except (EngineUnavailable, HandshakeFailed, TokenError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.2)

    def _handshake(self, token: str) -> None:
        nonce = secrets.token_urlsafe(32)
        answer = self._http.request("GET", "/handshake", query={"nonce": nonce})
        proof = answer.get("proof") if isinstance(answer, dict) else None
        if not isinstance(proof, str) or not hmac.compare_digest(proof, server_proof(token, nonce)):
            raise HandshakeFailed(
                "handshake_failed",
                "The program on the port could not prove it is the engine; the token was not sent.",
            )

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        if self._token is None:
            self.connect()
        try:
            return self._http.request(method, path, token=self._token, body=body)
        except Unauthorized:
            if self._given_token is not None:
                raise
            # The engine restarted and made a new token: read it, prove again, once.
            self.connect()
            return self._http.request(method, path, token=self._token, body=body)

    # --- the engine --------------------------------------------------------------------

    def health(self) -> Health:
        return Health.from_json(self._call("GET", "/health"))

    # --- documents -----------------------------------------------------------------------

    def analyze(
        self,
        path: PathLike,
        *,
        entities: Sequence[str] | None = None,
        threshold: float | None = None,
        allow_degraded: bool = False,
        timeout: float = 1800.0,
    ) -> Document:
        """Analyze a file and wait for the detections. The document then stays open in
        the engine for review until it is removed (or the engine stops)."""
        body = _detection(entities, threshold, allow_degraded)
        body["path"] = _path(path)
        accepted = self._call("POST", "/analyze", body)
        self.wait(accepted["job_id"], timeout=timeout)
        return Document(self, accepted["document_id"])

    def process(
        self,
        path: PathLike,
        output: PathLike,
        *,
        mode: Mode = Mode.PLACEHOLDER,
        entities: Sequence[str] | None = None,
        threshold: float | None = None,
        allow_degraded: bool = False,
        allow_unsupported: bool = False,
        overwrite: bool = False,
        save_mapping: bool = False,
        mapping_days: int | None = None,
        timeout: float = 1800.0,
    ) -> ExportResult:
        """Analyze and export in one step, without review: every detection is replaced.
        The output is written only if it passes verification."""
        body = _detection(entities, threshold, allow_degraded)
        body.update(_export(output, mode, allow_unsupported, overwrite, save_mapping, mapping_days))
        body["path"] = _path(path)
        accepted = self._call("POST", "/process", body)
        job = self.wait(accepted["job_id"], timeout=timeout)
        return Document(self, accepted["document_id"])._result(job)

    def document(self, document_id: str) -> Document:
        """A document already open in the engine."""
        return Document(self, document_id)

    def job(self, job_id: str) -> Job:
        return Job.from_json(self._call("GET", f"/jobs/{job_id}"))

    def wait(self, job_id: str, *, timeout: float = 1800.0) -> Job:
        """Wait for a job; a failed job raises its error (:class:`JobFailed` and its
        kinds)."""
        deadline = time.monotonic() + timeout
        pause = _POLL_SECONDS
        while True:
            job = self.job(job_id)
            if job.done:
                if not job.succeeded:
                    raise job_error(job)
                return job
            if time.monotonic() >= deadline:
                raise JobTimeout("job_timeout", f"The job did not finish in {timeout:g} s.")
            time.sleep(pause)
            pause = min(pause * 1.5, _POLL_MAX_SECONDS)

    # --- mappings ------------------------------------------------------------------------

    def mappings(self) -> list[SavedMapping]:
        return [SavedMapping.from_json(m) for m in self._call("GET", "/mappings")["mappings"]]

    def restore(self, mapping_id: str, text: str) -> Restored:
        """Put the originals back into ``text`` (an AI service's answer that carries the
        placeholders). The result holds the originals: keep it on this computer."""
        return Restored.from_json(
            self._call("POST", f"/mappings/{mapping_id}/restore", {"text": text})
        )

    def delete_mapping(self, mapping_id: str) -> None:
        self._call("DELETE", f"/mappings/{mapping_id}")

    def delete_all_mappings(self) -> int:
        """Delete every mapping and the key; returns how many there were."""
        deleted: int = self._call("DELETE", "/mappings")["deleted"]
        return deleted


class Document:
    """A document open in the engine: its detections, the review, the export."""

    def __init__(self, client: Client, document_id: str) -> None:
        self._client = client
        self.id = document_id

    def __repr__(self) -> str:
        return f"Document(id={self.id!r})"

    def info(self) -> DocumentInfo:
        return DocumentInfo.from_json(self._client._call("GET", f"/documents/{self.id}"))

    def entities(self) -> list[Entity]:
        """The detections. Each holds its original value: never log them."""
        data = self._client._call("GET", f"/documents/{self.id}/entities")
        return [Entity.from_json(e) for e in data["entities"]]

    def blocks(self) -> list[Block]:
        """The document's text, block by block."""
        data = self._client._call("GET", f"/documents/{self.id}/blocks")
        return [Block.from_json(b) for b in data["blocks"]]

    def decide(self, decisions: Iterable[Decision]) -> int:
        """Apply review decisions; returns how many detections changed."""
        body = {"decisions": [d.to_json() for d in decisions]}
        changed: int = self._client._call("POST", f"/documents/{self.id}/decisions", body)[
            "changed"
        ]
        return changed

    def approve(
        self, entity: Entity | str, *, replacement: str | None = None, everywhere: bool = True
    ) -> int:
        return self.decide([_decision(entity, Review.APPROVED, replacement, everywhere)])

    def reject(self, entity: Entity | str, *, everywhere: bool = True) -> int:
        """Keep the value: it is not sensitive (a false positive)."""
        return self.decide([_decision(entity, Review.REJECTED, None, everywhere)])

    def add(self, value: str, entity_type: str) -> int:
        """Mark a value the engine missed; every occurrence is found. Returns how many.

        The type "OTHER" is for any text at all, a whole clause for example (up to 5000
        characters)."""
        body = {"value": value, "entity_type": entity_type}
        added: int = self._client._call("POST", f"/documents/{self.id}/manual", body)["added"]
        return added

    def pages(self) -> list[PageSize]:
        """The sizes of the pages; empty for a format without pages (DOCX, XLSX, ...)."""
        return [PageSize.from_json(p) for p in self._layout()["pages"]]

    def places(self) -> dict[str, list[Place]]:
        """Where each detection is on the pages, by its id; an empty list for a value
        outside the page text (a comment, the title)."""
        return {
            entity: [Place.from_json(p) for p in places]
            for entity, places in self._layout()["places"].items()
        }

    def places_of(self, spans: Iterable[tuple[str, int, int]]) -> list[list[Place]]:
        """Where pieces of the text are on the pages: for each ``(block id, start, end)``,
        with offsets as in a detection. At most 2000 at a time. An empty list for text
        outside the pages."""
        body = {"spans": [{"block_id": b, "start": s, "end": e} for b, s, e in spans]}
        found = self._client._call("POST", f"/documents/{self.id}/places", body)
        return [[Place.from_json(p) for p in places] for places in found["places"]]

    def _layout(self) -> dict[str, Any]:
        layout: dict[str, Any] = self._client._call("GET", f"/documents/{self.id}/layout")
        return layout

    def page_picture(self, number: int, *, width: int = 1200, after: Mode | None = None) -> bytes:
        """A JPEG of a page (from 1), ``width`` pixels wide (100 to 3000). It shows what
        the document says: keep it on this computer. With ``after``: the page as the
        export would leave it now, the values replaced that way. Only the export itself
        is checked."""
        path = f"/documents/{self.id}/pages/{int(number)}?width={int(width)}"
        if after is not None:
            path += f"&after={Mode(after).value}"
        return base64.b64decode(self._client._call("GET", path)["data"])

    def formatting(self) -> Formatting:
        """Headings, bold text, lists, alignment, and the pictures in the text (DOCX,
        XLSX)."""
        return Formatting.from_json(self._client._call("GET", f"/documents/{self.id}/formatting"))

    def picture(self, number: int, *, width: int = 1200, after: Mode | None = None) -> bytes:
        """A JPEG of picture ``number`` (from 1) of ``formatting().pictures``, at most
        ``width`` pixels wide. With ``after``: as the export would leave it now."""
        path = f"/documents/{self.id}/pictures/{int(number)}?width={int(width)}"
        if after is not None:
            path += f"&after={Mode(after).value}"
        return base64.b64decode(self._client._call("GET", path)["data"])

    def areas(self) -> list[PageArea]:
        data = self._client._call("GET", f"/documents/{self.id}/areas")
        return [PageArea.from_json(a) for a in data["areas"]]

    def set_areas(self, areas: Iterable[PageArea]) -> list[PageArea]:
        """Set the areas to paint over: this list replaces the one before. The export
        removes whatever is under them, and is checked for it."""
        body = {"areas": [a.to_json() for a in areas]}
        data = self._client._call("POST", f"/documents/{self.id}/areas", body)
        return [PageArea.from_json(a) for a in data["areas"]]

    def redact(
        self,
        output: PathLike,
        *,
        mode: Mode = Mode.PLACEHOLDER,
        pending: Pending = Pending.REDACT,
        allow_unsupported: bool = False,
        overwrite: bool = False,
        save_mapping: bool = False,
        mapping_days: int | None = None,
        timeout: float = 1800.0,
    ) -> ExportResult:
        """Export with the review's decisions. The output is written only if it passes
        verification."""
        body = _export(output, mode, allow_unsupported, overwrite, save_mapping, mapping_days)
        body["document_id"] = self.id
        body["pending"] = Pending(pending).value
        accepted = self._client._call("POST", "/redact", body)
        return self._result(self._client.wait(accepted["job_id"], timeout=timeout))

    def report(self) -> Report:
        """The report of the last export: counts and checksums, never values."""
        return Report.from_json(self._client._call("GET", f"/documents/{self.id}/report"))

    def remove(self) -> None:
        """Close the document: the engine forgets it and its detections."""
        self._client._call("DELETE", f"/documents/{self.id}")

    def _result(self, job: Job) -> ExportResult:
        return ExportResult(
            document_id=self.id,
            verified=bool(job.verified),
            written=bool(job.written),
            mapping_id=job.mapping_id,
            report=self.report(),
        )


def _detection(
    entities: Sequence[str] | None, threshold: float | None, allow_degraded: bool
) -> dict[str, Any]:
    body: dict[str, Any] = {"allow_degraded": allow_degraded}
    if entities is not None:
        if isinstance(entities, str):
            raise TypeError("entities is a list of entity types, not one string")
        body["entities"] = list(entities)
    if threshold is not None:
        body["threshold"] = threshold
    return body


def _export(
    output: PathLike,
    mode: Mode,
    allow_unsupported: bool,
    overwrite: bool,
    save_mapping: bool,
    mapping_days: int | None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "output_path": _path(output),
        "mode": Mode(mode).value,
        "allow_unsupported": allow_unsupported,
        "overwrite": overwrite,
        "save_mapping": save_mapping,
    }
    if mapping_days is not None:
        body["mapping_days"] = mapping_days
    return body


def _decision(
    entity: Entity | str, status: Review, replacement: str | None, everywhere: bool
) -> Decision:
    return Decision(
        entity_id=entity.id if isinstance(entity, Entity) else entity,
        status=status,
        replacement=replacement,
        scope=Scope.EVERYWHERE if everywhere else Scope.ONE,
    )
