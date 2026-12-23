// File paths, for display and for suggesting where to save. The window never reads
// or writes files itself: the engine does, under its own path policy.

function split(path: string): { dir: string; name: string } {
  const cut = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  return cut < 0 ? { dir: "", name: path } : { dir: path.slice(0, cut + 1), name: path.slice(cut + 1) };
}

/** The last part of a path. */
export function fileName(path: string): string {
  return split(path.replace(/[\\/]+$/, "")).name || path;
}

/** The file's extension without the dot, lower case ("" when it has none). */
export function extension(path: string): string {
  const name = fileName(path);
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
}

/** "report.anonymized.pdf" next to "report.pdf", as the command line names it. */
export function suggestedOutput(source: string): string {
  const { dir, name } = split(source);
  const dot = name.lastIndexOf(".");
  return dot > 0
    ? `${dir}${name.slice(0, dot)}.anonymized${name.slice(dot)}`
    : `${dir}${name}.anonymized`;
}
