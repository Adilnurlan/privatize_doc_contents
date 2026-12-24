// The transport of a window (Tauri, a browser's secure context): fetch to 127.0.0.1,
// with no redirect, no cache and no credentials. A page's Content Security Policy
// should also allow only the engine's address (the desktop application's does).
import { HOST, type HttpRequest, type HttpResponse, type Transport } from "./client.ts";

export const fetchTransport: Transport = async (request: HttpRequest): Promise<HttpResponse> => {
  const init: RequestInit = {
    method: request.method,
    headers: request.headers,
    redirect: "error",
    cache: "no-store",
    credentials: "omit",
    signal: AbortSignal.timeout(request.timeoutMs),
  };
  if (request.body !== undefined) init.body = request.body;
  const response = await fetch(`http://${HOST}:${request.port}${request.path}`, init);
  return { status: response.status, body: await response.text() };
};
