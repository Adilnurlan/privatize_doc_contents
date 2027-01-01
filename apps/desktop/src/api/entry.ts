// The way in for a browser (ADR 0043). The address that `privacy-engine web` opens carries a
// code after "#". The code is taken out of the address and exchanged, once, for the engine's
// token, which stays in this tab's own storage: a reload keeps it, closing the tab drops it.
import { EngineUnavailable, type Connection } from "./sdk.ts";

const KEY = "privacy-engine-token";

/** No token and no code that works: the page was not opened from the terminal. */
export const NO_ENTRY = "no_entry";

export async function browserConnection(): Promise<Connection> {
  const code = location.hash.slice(1);
  if (code !== "") {
    history.replaceState(null, "", "/"); // first: also a code that fails leaves the address
    const answer = await fetch("/enter", { method: "POST", body: code }).catch(() => {
      throw new EngineUnavailable("engine_unreachable", "The engine does not answer.");
    });
    if (answer.ok) sessionStorage.setItem(KEY, ((await answer.json()) as { token: string }).token);
  }
  const token = sessionStorage.getItem(KEY);
  if (token === null) throw new EngineUnavailable(NO_ENTRY, "The page needs a new link.");
  return { port: Number(location.port), token };
}
