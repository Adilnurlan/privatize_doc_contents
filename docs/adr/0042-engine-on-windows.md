# 0042. The engine on Windows: what stands in place of modes, signals and the sandbox

Status: accepted, 2026-12-30. The engine only (command line, local API, SDKs); the packaged
application for Windows is a later step.

## Context

The engine was written and tested on macOS. On Windows 11 (Python 3.12, x86-64) no command
started:

* `block_network()` asked for `socket.sendmsg`, which Windows does not have. It failed half
  way, and `is_network_blocked()` then said the network was blocked.
* Files were written through `os.fchmod`, which Python 3.12 has on POSIX only.

Behind these two stood differences that do not stop a program, but weaken what it promises:

* asyncio's event loop on Windows connects and sends datagrams with calls of its own
  (`IocpProactor`), past the `socket` functions the guard replaces.
* A mode like `0600` means nothing. Who may open a file is said by its access control list,
  and a new file takes the list of its folder.
* Looking at a path like `\\server\share` connects to that server and signs in to it.
* `python.exe` of a virtual environment only starts the real interpreter as another process:
  a memory limit on the first one watches the wrong process.
* A program is looked for in the current folder first, which may be the folder with the
  documents.
* Output into a file or another program uses the old code page. The Russian one has no
  Kazakh letters: printing "Нұрлан" stopped the command.

## Decision

* **The guard is all or nothing** (`engine/offline.py`). What it replaces is one list, read
  completely before anything is changed. On Windows the list includes the two calls of
  `IocpProactor`. One connection is allowed: the pair of loopback sockets every event loop
  makes to wake itself, only inside `socket.socketpair`.
* **Access control lists in place of modes** (`engine/windows.py`, `engine/paths.py`). Files
  that were `0600` get a list with the user, the system and the administrators, before
  anything is written into them. The data folder must belong to the user and not be writable
  by others; a token readable by others is refused, as on macOS. Only the system's own
  libraries are called, through `ctypes`: no new dependency.
* **Paths of the local API**: only plain paths on a drive. Another computer's, devices and
  hidden streams of files are refused before they are looked at.
* **The probe** (0023) starts the real interpreter with a minimal environment, and its private
  memory is watched against the same limit.
* **Tesseract** (0018) is looked for where its installers put it, then in the absolute folders
  of `PATH`; never in the current folder.
* **UTF-8** for whatever the command line prints into a file or another program.

One fault found on the way is not about Windows. The probe took anything on the child's
standard output for a crash, and MuPDF prints its complaints about damaged files there. Of the
40 damaged PDFs of the tests, 15 were refused as "crashed", and two filled the pipe and hung
until the time limit. The child's answer now has a pipe of its own: eight of the 17 open, nine
are refused for their real reason.

## Not solved

* **No wall of the operating system.** Python's guard is the only one, and native code can go
  past it (0024). macOS's sandbox has no equal that can be given to one program from outside
  without changing it. A firewall rule for the packaged engine is planned with the installer:
  it needs an administrator once, and a fixed program to name.
* **Tesseract runs without a sandbox**, and the build for Windows is linked with a network
  library (libcurl), unlike Homebrew's. It is given the image through a pipe and no address,
  so it has no reason to connect; nothing prevents it.
* **Tesseract cannot open models under a path with letters outside the system's code page**:
  Kazakh letters on a Russian Windows, any Cyrillic on an English one. It resolves short names
  and links by itself, so neither helps. The engine says so at once and asks for another folder
  (`PRIVACY_ENGINE_MODELS_DIR`). The cure is a build of our own that asks Windows for UTF-8;
  that belongs to packaging.
* `scripts/verify_offline.sh` is for macOS. On Windows the connections of a running engine
  were looked at by hand.

## Measured

On a Ryzen 5 4600H (AVX2, no VNNI), Windows 11, with the models of `models-1`:

| Benchmark | macOS, 0.10.4 | Windows |
| --- | --- | --- |
| The corpus | 259 of 259 | 259 of 259 |
| Held-out split, precision and recall | 99.5 % | 99.5 % |
| Documents: values removed | 1057 of 1057 | 1057 of 1057 |
| Values found on held-out scans, clean and poor | 85.3 %, 82.3 % | 84.4 %, 81.7 % |

The scans are not quite the same: Windows' Georgia has no Kazakh letters, and texts with them
are set in Times New Roman there. FactRuEval was not run: its texts are not on this computer.

The window from the source (`npm run tauri dev`) builds there and starts the engine. Its 63
end-to-end tests pass in Edge against the built interface and a real engine. One of them had
to change: it added by hand an invented name that the model missed on macOS, and on this
processor the model finds it. A packaged application was not built.

On macOS (M1 Pro, 2026-12-31) the changes broke nothing: 2738 engine tests passed, the 12 of
Windows skipped, and the window's 63 end-to-end tests passed. The fault of the probe was there
too: 17 of the same 40 damaged PDFs were taken for a crash, now none.

## Consequences

* The names' model (0014) is stored in 8-bit numbers. ONNX Runtime warns that such models can
  lose accuracy on processors with AVX2 but without VNNI. Measured on one (below), it did not.
* A file open in another program cannot be replaced on Windows. The token is tried again for
  under a second; an open output file is an error, with nothing written.
* The tests run on both systems. Those about modes, the sandbox and links are skipped on
  Windows; `tests/security/test_windows.py` covers what stands in their place.
