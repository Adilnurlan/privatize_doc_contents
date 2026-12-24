# Offline verification

- Date: 2026-12-24 13:36 UTC
- Engine 0.1.0, Python 3.12.16, macOS 26.5.2 (arm64)
- Engine run: the packaged engine (bundle 182bd57b19fd, 13904 files)
- Models: en: en_core_web_md==3.8.0, ru: yeshpanovrustem/xlm-roberta-large-kaznerd@11a9cc854f82546f5f03850178b015e344f08dc1, kk: yeshpanovrustem/xlm-roberta-large-kaznerd@11a9cc854f82546f5f03850178b015e344f08dc1
- OCR: Tesseract (kaz+rus+eng, in the engine's sandbox), models verified
- Result: **PASSED**

| Check | Result | Detail |
|---|---|---|
| the packaged engine ran (not the project's) | pass | Python 3.12.16 |
| nothing in the packaged engine changed | pass | 13904 files, digest 182bd57b19fd26ef… |
| the engine's process is in the sandbox | pass |  |
| sandbox: TCP over IPv4 | pass | refused (EPERM) |
| sandbox: TCP over IPv6 | pass | refused (EPERM) |
| sandbox: UDP datagram | pass | refused (EPERM) |
| sandbox: name resolver, Unix socket | pass | refused (EPERM) |
| sandbox: name resolver, Mach service | pass | refused (not privileged) |
| sandbox: connect to loopback (a local proxy) | pass | refused (EPERM) |
| sandbox: listen on loopback (the local API) | pass | allowed |
| sandbox: TCP from a child process | pass | refused (EPERM) |
| workflow without the guard | pass | 20 documents {'csv': 4, 'docx': 4, 'text': 1, 'pdf': 5, 'image': 2, 'xlsx': 4}, 1332 detections |
| CLI commands | pass | {"doctor": 0, "analyze": 0, "anonymize": 0, "process": 0, "restore": 0, "mappings list": 0} |
| outbound events recorded (audit hook) | pass | none |
| binds other than loopback | pass | loopback ('::1', 0) ×1 |
| attempts refused by the guard (CLI) | pass | {} |
| local API in the sandbox (/health) | pass | offline=True, sandboxed=True |
| API jobs | pass | 22 of 22 succeeded |
| attempts refused by the guard (API) | pass | {} |
| sockets seen by lsof other than loopback | pass | 400 samples of 84 processes; none; allowed: TCP 127.0.0.1:61989 (LISTEN); TCP 127.0.0.1:61989->127.0.0.1:* (CLOSE_WAIT); TCP 127.0.0.1:61989->127.0.0.1:* (ESTABLISHED) |
| packages with network code are reviewed | pass | 30 of 85 runtime packages; unreviewed: none |
| packages marked not imported were not loaded | pass | 7 marked; loaded: none |

The engine ran in the kernel's sandbox with the profile the desktop application uses (`ENGINE_PROFILE`). The checks show what happened in this run, on these documents: they are evidence, not a proof that no input could make the engine try the network. The sandbox is the wall for what they did not cover.
