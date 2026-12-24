# privacy-engine-sdk

Python client of the privacy engine's local API. The engine detects and removes
personal and confidential information from documents, on this computer, before they
are shared with an AI service.

* Standard library only, Python 3.10 or newer.
* Talks to `127.0.0.1` and nowhere else. No proxy is used, no redirect is followed and
  no name is looked up.
* Documents never pass through the SDK: the engine reads and writes them by path.

Automatic detection is never complete. Look at the output before you share it.

## The engine must be running

Start the desktop application (it starts the engine), or run `privacy-engine serve`.
The SDK reads the engine's token from its data folder:

* macOS: `~/Library/Application Support/privacy-engine/api-token`;
* Linux: `$XDG_DATA_HOME/privacy-engine`;
* Windows: `%LOCALAPPDATA%\privacy-engine`;
* or `$PRIVACY_ENGINE_HOME`.

Before the token is sent, the engine proves it holds it. Another program listening on
the port gets nothing (`HandshakeFailed`). The engine only reads and writes inside the
folders it allows: by default your home folder, without hidden folders. Choose others
with `privacy-engine serve --allow-dir`.

## Use

```python
from privacy_engine_sdk import Client

client = Client()  # 127.0.0.1:8765; Client(port, home=...) otherwise
client.wait_ready()  # for an engine that is starting

# In one step, without review: every detection is replaced.
result = client.process("~/Documents/contract.docx", "~/Documents/contract.anon.docx")
print(result.verified, result.report.replaced_by_type)

# With review.
document = client.analyze("~/Documents/contract.docx")
for entity in document.entities():  # entity.original_text is the value: never log it
    if entity.entity_type == "ORGANIZATION" and entity.score < 0.6:
        document.reject(entity)  # a false positive: keep it
document.add("Falcon Holding", "ORGANIZATION")  # something the engine missed
result = document.redact("~/Documents/contract.reviewed.docx", save_mapping=True)

# Put the originals back into an AI's answer that carries the placeholders.
answer = "… [PERSON_001] signed on behalf of [ORGANIZATION_001] …"
restored = client.restore(result.mapping_id, answer)
print(restored.text)  # holds the originals: keep it on this computer
document.remove()
```

### Errors

Every error is an `EngineError` with the engine's stable `code`:

| Error | Raised when |
|---|---|
| `EngineUnavailable` | nothing answers on the port |
| `HandshakeFailed` | the program on the port is not the engine |
| `TokenError` | the token file is missing, unsafe or damaged |
| `NotFound` | a 404: no such file, document, detection or mapping |
| `PathNotAllowed` | a 403: the path is outside the allowed folders |
| `Conflict` | a 409, e.g. `output_exists` |
| `BadRequest` | a 400 or 422 |
| `JobFailed` | a job failed; subclasses below |
| `DocumentTooComplex`, `AnalysisTooLong`, `UnreadableDocument`, `ExportRefused`, `PendingReview`, `VerificationFailed`, `ModelMissing` | the job's reason |
| `JobTimeout` | waiting for a job ran out of time |

Messages hold no path and no value.

### Async code

The client is synchronous. Call it with `await asyncio.to_thread(client.process, …)`.

## Development

The SDK is tested from the repository against a real engine (`tests/sdk`):

```bash
uv run pytest tests/sdk
```

Design: `docs/adr/0025-python-sdk.md`.
