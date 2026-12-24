"""HTTP to the engine on 127.0.0.1, and nowhere else.

``http.client`` straight to the loopback address: no proxy is consulted (the
``HTTP_PROXY`` family of variables is never read), no redirect is followed, no name is
resolved, and no TLS is needed because nothing leaves the computer.
"""

from __future__ import annotations

import http.client
import json
from typing import Any
from urllib.parse import urlencode

from privacy_engine_sdk.errors import EngineError, EngineUnavailable, error_for

__all__ = ["HOST", "Http"]

HOST = "127.0.0.1"
PREFIX = "/api/v1"


class Http:
    def __init__(self, port: int, timeout: float) -> None:
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("port must be 1 to 65535")
        self.port = port
        self.timeout = timeout

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        body: Any = None,
        query: dict[str, str] | None = None,
    ) -> Any:
        """The answer's JSON (``None`` when empty); an error answer raises."""
        target = PREFIX + path + (f"?{urlencode(query)}" if query else "")
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        connection = http.client.HTTPConnection(HOST, self.port, timeout=self.timeout)
        try:
            connection.request(method, target, body=data, headers=headers)
            response = connection.getresponse()
            status = response.status
            payload = response.read()
        except (TimeoutError, ConnectionRefusedError, ConnectionResetError) as error:
            raise EngineUnavailable(
                "engine_unreachable",
                f"No engine answers on {HOST}:{self.port} ({type(error).__name__}).",
            ) from None
        except OSError as error:
            raise EngineUnavailable(
                "engine_unreachable", f"The engine cannot be reached: {error.strerror or error}."
            ) from None
        except http.client.HTTPException as error:
            raise EngineUnavailable(
                "engine_unreachable", f"The answer was not HTTP ({type(error).__name__})."
            ) from None
        finally:
            connection.close()
        if 200 <= status < 300:
            return json.loads(payload) if payload else None
        raise _error(status, payload)


def _error(status: int, payload: bytes) -> EngineError:
    try:
        error = json.loads(payload)["error"]
        return error_for(status, str(error["code"]), str(error.get("message", "")))
    except (ValueError, KeyError, TypeError):
        return error_for(status, "http_error", f"The engine answered with status {status}.")
