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
import { ExportScreen } from "./components/export/ExportScreen";
import { RestoreScreen } from "./components/restore/RestoreScreen";
import { ReviewScreen } from "./components/review/ReviewScreen";
import { SettingsScreen } from "./components/settings/SettingsScreen";
import { ThemeToggle } from "./components/ThemeToggle";
import { fileName } from "./paths";
import { useSettings } from "./settings";
import { t } from "./strings";

const SCREENS = [
  { key: "dashboard", label: t.nav.dashboard },
  { key: "review", label: t.nav.review },
  { key: "export", label: t.nav.export },
  { key: "restore", label: t.nav.restore },
  { key: "settings", label: t.nav.settings },
] as const;

type Screen = (typeof SCREENS)[number]["key"];

// Marked inside the analyzer only; a person marks an organization as ORGANIZATION.
const INTERNAL_TYPES = new Set(["MODEL_ORGANIZATION"]);

export default function App() {
  const engine = useEngine();
  const [settings, changeSettings] = useSettings();
  // This session's documents, in memory only: no history is kept (Phase 3 decision).
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [screen, setScreen] = useState<Screen>("dashboard");
  // The document open in review and export.
  const [current, setCurrent] = useState<string | null>(null);
  // What to look for. The review adds OTHER, which is only marked by hand.
  const types =
    engine.kind === "ready"
      ? engine.health.entity_types.filter((type) => !INTERNAL_TYPES.has(type))
      : [];

  const update = useCallback((key: string, change: Partial<Upload>) => {
    setUploads((list) => list.map((u) => (u.key === key ? { ...u, ...change } : u)));
  }, []);

  const addFiles = useCallback(
    (paths: string[]) => {
      for (const path of paths) {
        const key = crypto.randomUUID();
        setUploads((list) => [
          { key, path, name: fileName(path), jobId: null, documentId: null, error: null },
          ...list,
        ]);
        analyze(path, settings.entities).then(
          (accepted) => update(key, { jobId: accepted.job_id, documentId: accepted.document_id }),
          (error: unknown) => update(key, { error: errorBody(error) }),
        );
      }
    },
    [update, settings.entities],
  );

  const remove = useCallback((upload: Upload) => {
    setUploads((list) => list.filter((u) => u.key !== upload.key));
    setCurrent((id) => (id === upload.documentId ? null : id));
    if (upload.documentId !== null) void removeDocument(upload.documentId).catch(() => undefined);
  }, []);

  const open = (next: Screen) => (id: string) => {
    setCurrent(id);
    setScreen(next);
  };

  return (
    <Box sx={{ display: "grid", gridTemplateColumns: "190px minmax(0, 1fr)", height: "100vh" }}>
      <Sheet variant="soft" sx={{ p: 2, borderRight: "1px solid", borderColor: "divider" }}>
        <Typography level="title-lg" sx={{ mb: 2 }}>{t.appName}</Typography>
        <List size="sm" component="nav" aria-label={t.nav.label}>
          {SCREENS.map((item) => (
            <ListItem key={item.key}>
              <ListItemButton selected={item.key === screen} onClick={() => setScreen(item.key)}>
                {item.label}
              </ListItemButton>
            </ListItem>
          ))}
        </List>
      </Sheet>
      <Box sx={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
        <Box
          component="header"
          sx={{
            display: "flex",
            justifyContent: "flex-end",
            alignItems: "center",
            gap: 1.5,
            p: 1.5,
            borderBottom: "1px solid",
            borderColor: "divider",
          }}
        >
          <EngineStatus state={engine} />
          <ThemeToggle />
        </Box>
        <Box
          component="main"
          sx={{
            p: screen === "review" ? 2 : 3,
            flex: 1,
            minHeight: 0,
            // The review screen scrolls its own panes; the dashboard scrolls as a page.
            overflow: screen === "review" ? "hidden" : "auto",
          }}
        >
          {screen === "review" ? (
            <ReviewScreen
              uploads={uploads}
              documentId={current}
              onDocument={setCurrent}
              onExport={open("export")}
              types={types}
              mode={settings.mode}
              onMode={(mode) => changeSettings({ mode })}
            />
          ) : screen === "export" ? (
            <ExportScreen
              uploads={uploads}
              documentId={current}
              onDocument={setCurrent}
              onReview={open("review")}
              settings={settings}
            />
          ) : screen === "restore" ? (
            <RestoreScreen />
          ) : screen === "settings" ? (
            <SettingsScreen
              settings={settings}
              onChange={changeSettings}
              health={engine.kind === "ready" ? engine.health : null}
              types={types}
              onEngineRestarted={() => {
                setUploads([]);
                setCurrent(null);
              }}
            />
          ) : (
            <Dashboard
              state={engine}
              uploads={uploads}
              onFiles={addFiles}
              onRemove={remove}
              onReview={open("review")}
              onExport={open("export")}
            />
          )}
        </Box>
      </Box>
    </Box>
  );
}
