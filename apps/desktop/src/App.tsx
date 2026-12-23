import Box from "@mui/joy/Box";
import List from "@mui/joy/List";
import ListItem from "@mui/joy/ListItem";
import ListItemButton from "@mui/joy/ListItemButton";
import Sheet from "@mui/joy/Sheet";
import Typography from "@mui/joy/Typography";

import { useCallback, useState } from "react";

import { errorBody } from "./api/client";
import { analyze, removeDocument } from "./api/documents";
import { useEngine } from "./api/engine";
import { Dashboard } from "./components/Dashboard";
import type { Upload } from "./components/DocumentCard";
import { EngineStatus } from "./components/EngineStatus";
import { t } from "./strings";

const SCREENS = [
  { key: "dashboard", label: t.nav.dashboard, ready: true },
  { key: "review", label: t.nav.review, ready: false },
  { key: "export", label: t.nav.export, ready: false },
  { key: "settings", label: t.nav.settings, ready: false },
] as const;

/** The last part of a path, for display only (the window never reads the file). */
function fileName(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path;
}

export default function App() {
  const engine = useEngine();
  // This session's documents, in memory only: no history is kept (Phase 3 decision).
  const [uploads, setUploads] = useState<Upload[]>([]);

  const update = useCallback((key: string, change: Partial<Upload>) => {
    setUploads((list) => list.map((u) => (u.key === key ? { ...u, ...change } : u)));
  }, []);

  const addFiles = useCallback(
    (paths: string[]) => {
      for (const path of paths) {
        const key = crypto.randomUUID();
        setUploads((list) => [
          { key, name: fileName(path), jobId: null, documentId: null, error: null },
          ...list,
        ]);
        analyze(path).then(
          (accepted) => update(key, { jobId: accepted.job_id, documentId: accepted.document_id }),
          (error: unknown) => update(key, { error: errorBody(error) }),
        );
      }
    },
    [update],
  );

  const remove = useCallback((upload: Upload) => {
    setUploads((list) => list.filter((u) => u.key !== upload.key));
    if (upload.documentId !== null) void removeDocument(upload.documentId).catch(() => undefined);
  }, []);

  return (
    <Box sx={{ display: "grid", gridTemplateColumns: "220px 1fr", minHeight: "100vh" }}>
      <Sheet variant="soft" sx={{ p: 2, borderRight: "1px solid", borderColor: "divider" }}>
        <Typography level="title-lg" sx={{ mb: 2 }}>{t.appName}</Typography>
        <List size="sm">
          {SCREENS.map((screen) => (
            <ListItem key={screen.key}>
              <ListItemButton selected={screen.key === "dashboard"} disabled={!screen.ready}>
                {screen.label}
                {!screen.ready && (
                  <Typography level="body-xs" sx={{ ml: "auto" }}>{t.nav.soon}</Typography>
                )}
              </ListItemButton>
            </ListItem>
          ))}
        </List>
      </Sheet>
      <Box sx={{ display: "flex", flexDirection: "column" }}>
        <Box
          component="header"
          sx={{
            display: "flex",
            justifyContent: "flex-end",
            p: 1.5,
            borderBottom: "1px solid",
            borderColor: "divider",
          }}
        >
          <EngineStatus state={engine} />
        </Box>
        <Box component="main" sx={{ p: 3 }}>
          <Dashboard state={engine} uploads={uploads} onFiles={addFiles} onRemove={remove} />
        </Box>
      </Box>
    </Box>
  );
}
