import Alert from "@mui/joy/Alert";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";

import type { Source } from "../api/documents";
import type { EngineState } from "../api/engine";
import { modelsReady } from "../models";
import { inBrowser } from "../platform";
import { t } from "../strings";
import { DocumentCard, type Upload } from "./DocumentCard";
import { DropZone } from "./DropZone";

interface Props {
  state: EngineState;
  uploads: Upload[];
  onFiles: (files: Source[]) => void;
  onRemove: (upload: Upload) => void;
  onReview: (documentId: string) => void;
  onExport: (documentId: string) => void;
}

export function Dashboard({ state, uploads, onFiles, onRemove, onReview, onExport }: Props) {
  return (
    <Stack spacing={2} sx={{ maxWidth: 880 }}>
      <Typography level="h2">{t.dashboard.title}</Typography>
      <Typography level="body-md">{t.dashboard.lead}</Typography>
      {state.kind === "stopped" && <Alert color="danger">{t.dashboard.stoppedHint}</Alert>}
      {state.kind === "unavailable" && <Alert color="danger">{state.message}</Alert>}
      {state.kind === "ready" && !modelsReady(state.health.models) && (
        <Alert color="warning" data-testid="models-missing">{t.models.dashboardMissing}</Alert>
      )}
      {inBrowser && state.kind === "ready" && (
        <Alert color="warning" variant="soft" data-testid="browser-note">{t.web.extensions}</Alert>
      )}
      <DropZone disabled={state.kind !== "ready"} onFiles={onFiles} />
      <Typography level="title-lg">{t.upload.title}</Typography>
      <Typography level="body-xs">{inBrowser ? t.web.session : t.upload.session}</Typography>
      {uploads.length === 0 ? (
        <Typography level="body-sm" color="neutral">{t.upload.empty}</Typography>
      ) : (
        <Stack spacing={1.5} data-testid="documents">
          {uploads.map((upload) => (
            <DocumentCard
              key={upload.key}
              upload={upload}
              onRemove={() => onRemove(upload)}
              onReview={() => upload.documentId !== null && onReview(upload.documentId)}
              onExport={() => upload.documentId !== null && onExport(upload.documentId)}
            />
          ))}
        </Stack>
      )}
    </Stack>
  );
}
