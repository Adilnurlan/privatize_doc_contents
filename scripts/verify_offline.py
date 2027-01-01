"""Check, with the operating system's help, that the engine does not use the network.

    scripts/verify_offline.sh [--app PATH.app] [--quick] [--report FILE]

macOS only (ADR 0024). The engine runs in the kernel's sandbox with the profile the
desktop application uses (``ENGINE_PROFILE``), and this checks five things:

1. The sandbox holds: inside it, connections, datagrams and the system's name resolver
   are refused by the kernel (``engine/evaluation/network_walls.py``). Without this a
   passing run would prove nothing.
2. Nothing tries. In the sandbox, with an audit hook that records every socket, name
   lookup and HTTP event, the whole workflow runs: every format of the synthetic
   corpus, images and a scanned PDF through OCR, with all models, first without the
   in-process guard, then the CLI's analyze, anonymize, process, restore and mappings.
   No outbound event may be recorded, and the guard may refuse nothing.
3. The local API, started like the desktop application starts it, does the same work
   over loopback (from outside the sandbox, as the window does); its ``/health``
   reports zero refused attempts.
4. So does ``privacy-engine web`` (ADR 0043), started as a person starts it: documents
   are sent to it, exported in memory and fetched back, one of each kind.
5. ``lsof`` samples the engine and its children, 0.2 s apart: the only sockets allowed
   are the API's listening socket and loopback connections to it.

It also reports which runtime packages carry network code (the reviewed list,
``docs/security/network-code.toml``) and that those marked ``imported = false`` were
not loaded. Documents are invented; everything is written in a private temporary
folder, removed at the end. The report (Markdown) goes to standard output, or to
``--report FILE``. Exit code 1 when a check failed.

``--engine-python`` (``--app`` in the shell script) runs the engine with another
interpreter: the packaged engine (ADR 0027), ``…/Resources/engine/bin/python3`` of the
built application. The sandboxed run, the local API and the package audit then use that
engine's own code and packages, and its ``bundle.json`` digest is checked again at the
end: nothing in the packaged engine may have changed.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if "--inside" not in sys.argv:
    # Inside the sandbox the engine is the one of the interpreter running this (the
    # project's, or the packaged one), not the project folder's.
    sys.path.insert(0, str(ROOT))

NETWORK_LIST = ROOT / "docs" / "security" / "network-code.toml"
LSOF = "/usr/sbin/lsof"
PS = "/bin/ps"
SAMPLE_SECONDS = 0.2
JOB_SECONDS = 900.0
_LOOPBACK = r"(?:127\.0\.0\.1|\[::1\]|localhost)"
_ALLOWED_SOCKET = re.compile(
    rf"^(?:{_LOOPBACK}:\d+ \(LISTEN\)|{_LOOPBACK}:\d+->{_LOOPBACK}:\d+(?: \(\w+\))?)$"
)


# --- Inside the sandbox ----------------------------------------------------------


_OUTBOUND = {
    "socket.connect",
    "socket.sendto",
    "socket.sendmsg",
    "socket.getaddrinfo",
    "socket.gethostbyname",
    "socket.gethostbyaddr",
    "socket.getnameinfo",
    "http.client.connect",
    "http.client.send",
    "urllib.Request",
    "ftplib.connect",
    "smtplib.connect",
}


class _Recorder:
    """An audit hook: outbound network events, and binds that are not loopback."""

    def __init__(self) -> None:
        self.paused = False
        self.events: Counter[str] = Counter()
        self.binds: Counter[str] = Counter()

    def __call__(self, event: str, args: tuple[Any, ...]) -> None:
        if self.paused:
            return
        if event in _OUTBOUND:
            self.events[f"{event} {_target(event, args)}"] += 1
        elif event == "socket.bind":
            target = _target(event, args)
            kind = "loopback" if re.match(r"^\('?(?:127\.|::1|localhost)", target) else "OTHER"
            self.binds[f"{kind} {target}"] += 1


def _target(event: str, args: tuple[Any, ...]) -> str:
    """Where an event goes: an address, never a document value (none is sent)."""
    try:
        if event in ("socket.connect", "socket.bind") and len(args) >= 2:
            return repr(args[1])[:80]
        if event == "socket.sendto" and len(args) >= 2:
            return repr(args[1])[:80]
        if event == "socket.getaddrinfo" and args:
            return repr(args[0])[:80]
        if event == "urllib.Request" and args:
            return str(args[0])[:80]
        if event == "http.client.connect" and len(args) >= 3:
            return f"{args[1]}:{args[2]}"[:80]
    except Exception:
        return "?"
    return ""


def _inside(work: Path) -> int:
    recorder = _Recorder()
    sys.addaudithook(recorder)

    from engine.evaluation.network_walls import check_walls
    from engine.sandbox import process_sandboxed

    result: dict[str, Any] = {"sandboxed": process_sandboxed()}
    recorder.paused = True  # the checks make the kernel refuse on purpose
    result["walls"] = [[c.name, c.passed, c.detail] for c in check_walls()]
    recorder.paused = False
    result["workflow"] = _workflow_without_guard(work / "docs")
    result["cli"] = _cli(work)
    import engine.api.app
    import engine.api.server  # noqa: F401
    from engine.offline import blocked_attempts

    result["guard_refused"] = blocked_attempts()
    result["events"] = dict(recorder.events)
    result["binds"] = dict(recorder.binds)
    result["modules"] = sorted({name.split(".")[0] for name in sys.modules})
    result["engine"] = {"python": sys.version.split()[0], "prefix": sys.prefix}
    # The packages of this interpreter: the packaged engine's own when it runs this.
    result["audit"] = _audit(set(result["modules"]))
    (work / "inside.json").write_text(json.dumps(result), encoding="utf-8")
    return 0


def _workflow_without_guard(docs: Path) -> dict[str, Any]:
    """Every document analyzed, anonymized and verified, with nothing blocking the
    network in Python: only the kernel would."""
    from engine.config import EngineSettings
    from engine.core.anonymization.models import AnonymizationMode, PendingPolicy
    from engine.core.detection.analyzer import Analyzer
    from engine.core.pipeline.documents import export_document, load_untrusted
    from engine.ocr import ocr_status
    from engine.offline import is_network_blocked
    from engine.parsers.base import SourceFile

    if is_network_blocked():
        raise SystemExit("the guard is on: this part must run without it")
    analyzer = Analyzer(EngineSettings())
    formats: Counter[str] = Counter()
    failed = []
    found = 0
    for path in sorted(docs.iterdir()):
        try:
            loaded = load_untrusted(SourceFile(path.name, path.read_bytes()))
            analysis = analyzer.analyze(loaded.document)
            outcome = export_document(
                loaded,
                analysis,
                AnonymizationMode.PLACEHOLDER,
                PendingPolicy.REDACT,
                allow_unsupported=True,
            )
        except Exception as error:
            failed.append(f"{path.name}: {type(error).__name__}")
            continue
        formats[loaded.document.format.value] += 1
        found += len(analysis.entities)
        if not outcome.report.verification.passed:
            failed.append(f"{path.name}: verification")
    available, ocr = ocr_status()
    return {
        "documents": sum(formats.values()),
        "formats": dict(formats),
        "detections": found,
        "models": dict(analyzer.models),
        "ocr": ocr if available else f"not available: {ocr}",
        "failed": failed,
    }


def _cli(work: Path) -> dict[str, Any]:
    """The CLI in this process: its callback turns the guard on, so from here on the
    guard counts what it refuses."""
    from typer.testing import CliRunner

    from engine.cli.main import app

    runner = CliRunner()
    docs = work / "docs"
    out = work / "cli"
    out.mkdir()
    source = next(p for p in sorted(docs.iterdir()) if p.suffix == ".docx")
    steps: list[tuple[str, list[str], str | None]] = [
        ("doctor", ["doctor"], None),
        ("analyze", ["analyze", str(source), "-o", str(out / "a.analysis")], None),
        (
            "anonymize",
            ["anonymize", str(source), "-a", str(out / "a.analysis"), "-o", str(out / "a.docx")],
            None,
        ),
        (
            "process",
            ["process", str(source), "-o", str(out / "p.docx"), "--save-mapping"],
            None,
        ),
    ]
    results: dict[str, Any] = {}
    mapping_id = ""
    for name, arguments, given in steps:
        done = runner.invoke(app, arguments, input=given)
        results[name] = done.exit_code
        if name == "process" and done.exit_code == 0:
            mapping_id = done.stdout.strip().splitlines()[-1]
    if mapping_id:
        restored = runner.invoke(app, ["restore", mapping_id], input="[PERSON_001]\n")
        results["restore"] = restored.exit_code
    else:
        results["restore"] = "no mapping"
    results["mappings list"] = runner.invoke(app, ["mappings", "list"]).exit_code
    return results


# --- Outside: the engine as the desktop application starts it ----------------------


@dataclass
class Sampler:
    """``lsof`` over the watched processes and their children."""

    roots: set[int] = field(default_factory=set)
    samples: int = 0
    processes: set[int] = field(default_factory=set)
    allowed: Counter[str] = field(default_factory=Counter)
    other: Counter[str] = field(default_factory=Counter)
    _stop: threading.Event = field(default_factory=threading.Event)

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self._run, daemon=True)
        thread.start()
        return thread

    def stop(self, thread: threading.Thread) -> None:
        self._stop.set()
        thread.join()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.sample()
            self._stop.wait(SAMPLE_SECONDS)

    @staticmethod
    def _tree(roots: set[int]) -> set[int]:
        table = subprocess.run(  # noqa: S603 (fixed arguments)
            [PS, "-A", "-o", "pid=,ppid="], capture_output=True, text=True, check=False
        ).stdout
        children: dict[int, list[int]] = {}
        for line in table.splitlines():
            pid, ppid = (int(x) for x in line.split())
            children.setdefault(ppid, []).append(pid)
        tree, pending = set(), list(roots)
        while pending:
            pid = pending.pop()
            if pid not in tree:
                tree.add(pid)
                pending.extend(children.get(pid, ()))
        return tree

    def sample(self) -> None:
        # Read once: the main thread empties it when a run ends, and ``lsof`` given no
        # process lists the sockets of the whole computer.
        roots = self.roots
        if not roots:
            return
        pids = self._tree(roots)
        listing = subprocess.run(  # noqa: S603 (fixed arguments, numeric pids)
            [LSOF, "-nP", "-a", "-i", "-p", ",".join(map(str, sorted(pids)))],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        self.samples += 1
        self.processes |= pids
        for line in listing.splitlines()[1:]:
            columns = line.split(None, 8)
            if len(columns) < 9:
                continue
            kind, name = columns[7], columns[8]
            entry = f"{kind} {name}"
            if kind == "TCP" and _ALLOWED_SOCKET.match(name):
                # The client's port changes with each connection.
                self.allowed[re.sub(r"->(\S+):\d+", r"->\1:*", entry)] += 1
            else:
                self.other[entry] += 1


def _documents(docs: Path, quick: bool) -> None:
    """The synthetic corpus in every format, images, files with QR codes, a scanned PDF."""
    from engine.evaluation.corpus import load_corpus
    from engine.evaluation.document_corpus import build_cases
    from engine.evaluation.fuzz import code_seeds, image_seeds
    from tests.documents.pdf_builder import build_pdf

    cases = build_cases(load_corpus(sorted((ROOT / "tests/fixtures/corpus").glob("*.yaml"))))
    seen: set[str] = set()
    for case in cases:
        if quick and case.format.value in seen:
            continue
        seen.add(case.format.value)
        (docs / f"{case.id}.{case.format.value}").write_bytes(case.data)
    for seed in (*image_seeds(), *code_seeds()):
        (docs / seed.name).write_bytes(seed.data)
    (docs / "scanned.pdf").write_bytes(build_pdf(scanned_page=True))
    (docs / "notes.txt").write_text(
        "Встреча: Айгерим Тестова, ИИН 900101300123, тел. +7 701 000 00 01.\n"
        "Contact John Testman at john.testman@example.com, server 10.20.30.40.\n",
        encoding="utf-8",
    )


def _environment(work: Path, models: Path) -> dict[str, str]:
    """Nothing of the user's: a private home and data folder, a test key file, the
    installed models. No proxy settings are passed on."""
    home = work / "home"
    home.mkdir()
    return {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin",
        "HOME": str(home),
        "TMPDIR": str(work / "tmp"),
        "LANG": "en_US.UTF-8",
        "PRIVACY_ENGINE_HOME": str(work / "data"),
        "PRIVACY_ENGINE_MODELS_DIR": str(models),
        "PRIVACY_ENGINE_KEY_FILE": str(work / "data" / "test-key"),
    }


def _sandboxed(command: list[str]) -> list[str]:
    from engine.sandbox import ENGINE_PROFILE, SANDBOX_EXEC

    return [str(SANDBOX_EXEC), "-p", ENGINE_PROFILE, *command]


def _run_inside(work: Path, env: dict[str, str], sampler: Sampler, python: Path) -> dict[str, Any]:
    child = subprocess.Popen(  # noqa: S603 (the engine's interpreter, this script)
        _sandboxed([str(python), "-I", "-B", str(Path(__file__).resolve()), "--inside", str(work)]),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    sampler.roots = {child.pid}
    _, errors = child.communicate()
    sampler.roots = set()
    if child.returncode != 0:
        tail = "\n".join(errors.strip().splitlines()[-5:])
        raise SystemExit(f"the sandboxed run failed ({child.returncode}):\n{tail}")
    result: dict[str, Any] = json.loads((work / "inside.json").read_text(encoding="utf-8"))
    return result


class _Api:
    def __init__(self, port: int, token: str) -> None:
        self.base = f"http://127.0.0.1:{port}/api/v1"
        self.token = token
        # No proxy: the request goes straight to loopback.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        request = urllib.request.Request(  # noqa: S310 (http://127.0.0.1 only)
            self.base + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        with self.opener.open(request, timeout=60) as answer:
            data = answer.read()
        return json.loads(data) if data else None

    def raw(self, method: str, url: str, body: bytes | None, headers: dict[str, str]) -> bytes:
        request = urllib.request.Request(  # noqa: S310 (http://127.0.0.1 only)
            url, method=method, data=body, headers=headers
        )
        with self.opener.open(request, timeout=60) as answer:
            data: bytes = answer.read()
        return data

    def wait(self, job_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + JOB_SECONDS
        while time.monotonic() < deadline:
            job: dict[str, Any] = self.call("GET", f"/jobs/{job_id}")
            if job["status"] in ("succeeded", "failed"):
                return job
            time.sleep(0.2)
        raise SystemExit("an API job did not finish")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _run_server(work: Path, env: dict[str, str], sampler: Sampler, python: Path) -> dict[str, Any]:
    port = _free_port()
    docs = work / "docs"
    server = subprocess.Popen(  # noqa: S603 (the engine's interpreter, fixed arguments)
        _sandboxed(
            [
                # As the desktop application starts the packaged engine.
                str(python),
                "-I",
                "-B",
                "-m",
                "engine.cli.main",
                "serve",
                "--port",
                str(port),
                "--allow-dir",
                str(docs),
                "--exit-with-stdin",
            ]
        ),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    sampler.roots = {server.pid}
    result: dict[str, Any] = {"port": port, "jobs": {}}
    try:
        token_file = Path(env["PRIVACY_ENGINE_HOME"]) / "api-token"
        api = None
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and server.poll() is None:
            try:
                api = _Api(port, token_file.read_text(encoding="utf-8").strip())
                api.call("GET", "/health")
                break
            except (OSError, urllib.error.URLError):
                api = None
                time.sleep(0.2)
        if api is None:
            raise SystemExit("the sandboxed server did not start")
        health = api.call("GET", "/health")
        result["health_before"] = {
            k: health[k] for k in ("offline", "sandboxed", "network_attempts")
        }
        out = work / "api"
        out.mkdir()
        server_out = docs / "out"
        server_out.mkdir()
        jobs: dict[str, str] = {}
        for path in sorted(p for p in docs.iterdir() if p.is_file()):
            accepted = api.call("POST", "/analyze", {"path": str(path)})
            job = api.wait(accepted["job_id"])
            if job["status"] != "succeeded":
                jobs[f"analyze {path.name}"] = job["status"]
                continue
            document = accepted["document_id"]
            api.call("GET", f"/documents/{document}")
            api.call("GET", f"/documents/{document}/entities")
            api.call("GET", f"/documents/{document}/blocks")
            redact = api.call(
                "POST",
                "/redact",
                {
                    "document_id": document,
                    "output_path": str(server_out / path.name),
                    "allow_unsupported": True,
                },
            )
            job = api.wait(redact["job_id"])
            jobs[f"analyze, redact {path.name}"] = job["status"]
            api.call("GET", f"/documents/{document}/report")
        source = next(p for p in sorted(docs.iterdir()) if p.suffix == ".docx")
        process = api.call(
            "POST",
            "/process",
            {
                "path": str(source),
                "output_path": str(server_out / f"processed-{source.name}"),
                "allow_unsupported": True,
                "save_mapping": True,
            },
        )
        job = api.wait(process["job_id"])
        jobs[f"process {source.name}"] = job["status"]
        if job.get("mapping_id"):
            restored = api.call(
                "POST", f"/mappings/{job['mapping_id']}/restore", {"text": "[PERSON_001]"}
            )
            jobs["restore"] = "succeeded" if "text" in restored else "failed"
        api.call("GET", "/mappings")
        result["jobs"] = jobs
        health = api.call("GET", "/health")
        result["health_after"] = {
            k: health[k] for k in ("offline", "sandboxed", "network_attempts")
        }
    finally:
        sampler.sample()
        sampler.roots = set()
        if server.stdin:
            server.stdin.close()  # the engine stops when its standard input closes
        try:
            server.wait(timeout=30)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
    return result


def _run_web(work: Path, env: dict[str, str], sampler: Sampler, python: Path) -> dict[str, Any]:
    """``privacy-engine web`` as a person starts it: it puts its engine in the sandbox
    itself. This stands in for the browser (the page itself is tested in one: e2e)."""
    page = work / "page"
    (page / "assets").mkdir(parents=True)
    (page / "index.html").write_text("<!doctype html>", encoding="utf-8")
    port = _free_port()
    origin = f"http://127.0.0.1:{port}"
    arguments = ["web", "--no-browser", "--port", str(port), "--page", str(page)]
    command = subprocess.Popen(  # noqa: S603 (the engine's interpreter, fixed arguments)
        [str(python), "-I", "-B", "-m", "engine.cli.main", *arguments],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        # A check started in the background ignores Ctrl+C, and so would what it starts.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    )
    sampler.roots = {command.pid}
    jobs: dict[str, str] = {}
    result: dict[str, Any] = {"jobs": jobs}
    try:
        code = None
        for line in command.stderr or ():
            if found := re.search(re.escape(origin) + r"/#(\S+)", line):
                code = found.group(1)
                break
        if code is None:
            raise SystemExit("privacy-engine web did not start")
        api = _Api(port, "")
        entered = api.raw("POST", f"{origin}/enter", code.encode(), {"Origin": origin})
        api.token = json.loads(entered)["token"]
        own = {"Authorization": f"Bearer {api.token}", "Origin": origin}
        kinds = {p.suffix: p for p in sorted((work / "docs").iterdir()) if p.is_file()}
        for path in (*kinds.values(), work / "docs" / "scanned.pdf"):
            about = {"name": path.name}
            accepted = json.loads(
                api.raw(
                    "POST",
                    f"{api.base}/upload",
                    path.read_bytes(),
                    {**own, "X-Document": urllib.parse.quote(json.dumps(about))},
                )
            )
            document = accepted["document_id"]
            job = api.wait(accepted["job_id"])
            if job["status"] == "succeeded":
                api.call("GET", f"/documents/{document}/entities")
                body = {"document_id": document, "allow_unsupported": True}
                job = api.wait(api.call("POST", "/export", body)["job_id"])
            if job["status"] == "succeeded":
                url = f"{api.base}/documents/{document}/file"
                job["status"] = "succeeded" if api.raw("GET", url, None, own) else "empty"
            jobs[f"upload, export, fetch {path.name}"] = job["status"]
        health = api.call("GET", "/health")
        result["health"] = {k: health[k] for k in ("offline", "sandboxed", "network_attempts")}
    finally:
        sampler.sample()
        sampler.roots = set()
        command.send_signal(signal.SIGINT)  # Ctrl+C
        try:
            command.wait(timeout=30)
        except subprocess.TimeoutExpired:
            command.kill()
            command.wait()
    with socket.socket() as probe:
        listening = probe.connect_ex(("127.0.0.1", port)) == 0
    result["stopped"] = command.returncode == 0 and not listening
    return result


def _audit(loaded: set[str]) -> dict[str, Any]:
    import importlib.metadata as metadata

    from engine.evaluation.network_audit import network_code, runtime_distributions

    distributions = runtime_distributions()
    found = network_code(distributions)
    reviewed = tomllib.loads(NETWORK_LIST.read_text(encoding="utf-8"))["packages"]
    unreviewed = sorted(
        name
        for name, code in found.items()
        if not code.modules <= set(reviewed.get(name, {}).get("modules", ()))
        or not code.functions <= set(reviewed.get(name, {}).get("functions", ()))
    )
    tops = metadata.packages_distributions()
    imported_anyway = sorted(
        name
        for name, entry in reviewed.items()
        if entry.get("imported") is False
        and any(top in loaded for top, dists in tops.items() if name in {_norm(d) for d in dists})
    )
    return {
        "runtime": len(distributions),
        "with_network_code": len(found),
        "unreviewed": unreviewed,
        "not_imported_claims": sum(1 for e in reviewed.values() if e.get("imported") is False),
        "imported_anyway": imported_anyway,
    }


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _report(
    inside: dict[str, Any],
    server: dict[str, Any],
    web: dict[str, Any],
    sampler: Sampler,
    bundle: dict[str, Any] | None,
) -> tuple[bool, str]:
    from engine import __version__

    audit = inside["audit"]
    checks: list[tuple[str, bool, str]] = []
    if bundle is not None:
        checks.append(
            (
                "the packaged engine ran (not the project's)",
                Path(inside["engine"]["prefix"]).resolve() == Path(bundle["path"]).resolve(),
                f"Python {inside['engine']['python']}",
            )
        )
        checks.append(
            (
                "nothing in the packaged engine changed",
                bundle["after"] == bundle["digest"],
                f"{bundle['files']} files, digest {bundle['digest'][:16]}…",
            )
        )
    walls = inside["walls"]
    checks.append(("the engine's process is in the sandbox", inside["sandboxed"], ""))
    checks.extend((f"sandbox: {name}", passed, detail) for name, passed, detail in walls)
    workflow = inside["workflow"]
    checks.append(
        (
            "workflow without the guard",
            not workflow["failed"],
            f"{workflow['documents']} documents {workflow['formats']}, "
            f"{workflow['detections']} detections"
            + (f"; failed: {', '.join(workflow['failed'])}" if workflow["failed"] else ""),
        )
    )
    cli = inside["cli"]
    checks.append(("CLI commands", all(code == 0 for code in cli.values()), json.dumps(cli)))
    events = inside["events"]
    checks.append(
        (
            "outbound events recorded (audit hook)",
            not events,
            "none" if not events else "; ".join(f"{e} ×{n}" for e, n in events.items()),
        )
    )
    other_binds = {b: n for b, n in inside["binds"].items() if b.startswith("OTHER")}
    checks.append(
        (
            "binds other than loopback",
            not other_binds,
            "; ".join(f"{b} ×{n}" for b, n in inside["binds"].items()) or "none",
        )
    )
    checks.append(
        (
            "attempts refused by the guard (CLI)",
            not inside["guard_refused"],
            str(inside["guard_refused"]),
        )
    )
    before, after = server["health_before"], server["health_after"]
    checks.append(
        (
            "local API in the sandbox (/health)",
            before["sandboxed"] and before["offline"] and after["sandboxed"],
            f"offline={before['offline']}, sandboxed={before['sandboxed']}",
        )
    )
    jobs = server["jobs"]
    checks.append(
        (
            "API jobs",
            bool(jobs) and all(status == "succeeded" for status in jobs.values()),
            f"{sum(s == 'succeeded' for s in jobs.values())} of {len(jobs)} succeeded"
            + "".join(f"; {j}: {s}" for j, s in jobs.items() if s != "succeeded"),
        )
    )
    checks.append(
        (
            "attempts refused by the guard (API)",
            not after["network_attempts"],
            str(after["network_attempts"]),
        )
    )
    health, jobs = web["health"], web["jobs"]
    checks.append(
        (
            "window in a browser: its engine in the sandbox (/health)",
            health["sandboxed"] and health["offline"],
            f"offline={health['offline']}, sandboxed={health['sandboxed']}",
        )
    )
    checks.append(
        (
            "window in a browser: documents sent, exported, fetched",
            bool(jobs) and all(status == "succeeded" for status in jobs.values()),
            f"{sum(s == 'succeeded' for s in jobs.values())} of {len(jobs)} succeeded"
            + "".join(f"; {j}: {s}" for j, s in jobs.items() if s != "succeeded"),
        )
    )
    checks.append(
        (
            "window in a browser: attempts refused by the guard",
            not health["network_attempts"],
            str(health["network_attempts"]),
        )
    )
    checks.append(
        ("window in a browser: the engine stops with the command", web["stopped"], "Ctrl+C")
    )
    checks.append(
        (
            "sockets seen by lsof other than loopback",
            not sampler.other and sampler.samples > 0,
            f"{sampler.samples} samples of {len(sampler.processes)} processes; "
            + ("; ".join(f"{s} ×{n}" for s, n in sampler.other.items()) or "none")
            + "; allowed: "
            + ("; ".join(sorted(sampler.allowed)) or "none"),
        )
    )
    checks.append(
        (
            "packages with network code are reviewed",
            not audit["unreviewed"],
            f"{audit['with_network_code']} of {audit['runtime']} runtime packages; "
            f"unreviewed: {', '.join(audit['unreviewed']) or 'none'}",
        )
    )
    checks.append(
        (
            "packages marked not imported were not loaded",
            not audit["imported_anyway"],
            f"{audit['not_imported_claims']} marked; loaded: "
            + (", ".join(audit["imported_anyway"]) or "none"),
        )
    )
    passed = all(ok for _, ok, _ in checks)
    lines = [
        "# Offline verification",
        "",
        f"- Date: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        f"- Engine {__version__}, Python {inside['engine']['python']}, "
        f"macOS {platform.mac_ver()[0]} ({platform.machine()})",
        "- Engine run: "
        + (
            f"the packaged engine (bundle {bundle['digest'][:12]}, {bundle['files']} files)"
            if bundle is not None
            else "the project's virtual environment"
        ),
        f"- Models: {', '.join(f'{k}: {v}' for k, v in workflow['models'].items())}",
        f"- OCR: {workflow['ocr']}",
        f"- Result: **{'PASSED' if passed else 'FAILED'}**",
        "",
        "| Check | Result | Detail |",
        "|---|---|---|",
    ]
    lines += [
        f"| {name} | {'pass' if ok else 'FAIL'} | {detail.replace('|', '/')} |"
        for name, ok, detail in checks
    ]
    lines += [
        "",
        "The engine ran in the kernel's sandbox with the profile the desktop application "
        "uses (`ENGINE_PROFILE`). The checks show what happened in this run, on these "
        "documents: they are evidence, not a proof that no input could make the engine "
        "try the network. The sandbox is the wall for what they did not cover.",
        "",
    ]
    return passed, "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="one document per format")
    parser.add_argument("--report", type=Path, help="write the report here")
    parser.add_argument(
        "--engine-python",
        type=Path,
        default=Path(sys.executable),
        help="the engine's interpreter (the packaged engine's bin/python3)",
    )
    parser.add_argument("--inside", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.inside:
        return _inside(args.inside)
    from engine.evaluation.bundle import bundle_digest, bundle_of, read_manifest

    python: Path = args.engine_python
    if not python.is_file():
        print(f"{python} is not an interpreter.", file=sys.stderr)
        return 2
    packaged = bundle_of(python)
    bundle: dict[str, Any] | None = None
    if packaged is not None:
        manifest = read_manifest(packaged)
        bundle = {"path": str(packaged), "digest": manifest["bundle_digest"]}
        bundle["before"], bundle["files"] = bundle_digest(packaged)
        if bundle["before"] != bundle["digest"]:
            print("The packaged engine differs from its bundle.json.", file=sys.stderr)
            return 1

    from engine.models.registry import models_dir
    from engine.sandbox import process_sandboxed, sandbox_available

    if sys.platform != "darwin" or not sandbox_available():
        print("verify_offline needs macOS's sandbox-exec.", file=sys.stderr)
        return 2
    if process_sandboxed():
        print("Run this outside a sandbox: it starts the engine in one.", file=sys.stderr)
        return 2
    if not Path(LSOF).is_file():
        print(f"{LSOF} is missing.", file=sys.stderr)
        return 2
    models = models_dir()
    work = Path(tempfile.mkdtemp(prefix="verify-offline-"))
    try:
        for folder in ("docs", "tmp", "data"):
            (work / folder).mkdir(mode=0o700)
        _documents(work / "docs", args.quick)
        env = _environment(work, models)
        sampler = Sampler()
        thread = sampler.start()
        try:
            print("sandboxed run: walls, workflow without the guard, CLI…", file=sys.stderr)
            inside = _run_inside(work, env, sampler, python)
            print("sandboxed local API…", file=sys.stderr)
            server = _run_server(work, env, sampler, python)
            print("the window in a browser…", file=sys.stderr)
            web = _run_web(work, env, sampler, python)
        finally:
            sampler.stop(thread)
        if bundle is not None and packaged is not None:
            bundle["after"], _ = bundle_digest(packaged)
        passed, report = _report(inside, server, web, sampler, bundle)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
        print(f"report written to {args.report}", file=sys.stderr)
    else:
        print(report)
    return 0 if passed else 1


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
