import Alert from "@mui/joy/Alert";
import Button from "@mui/joy/Button";
import Card from "@mui/joy/Card";
import Chip from "@mui/joy/Chip";
import LinearProgress from "@mui/joy/LinearProgress";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";

import { errorBody } from "../api/client";
import { useDocument, useJob } from "../api/documents";
import type { ApiErrorBody, DocumentView } from "../api/types";
import { entityName, errorText, t } from "../strings";
import { warningText } from "../warnings";

/** A document of this session: the file's name, and what the engine did with it. */
export interface Upload {
  key: string;
  // Where the file is (in a browser its name); kept in memory only, like the whole list.
  path: string;
  name: string;
  jobId: string | null;
  documentId: string | null;
  error: ApiErrorBody | null; // the request itself was refused
}

interface Props {
  upload: Upload;
  onRemove: () => void;
  onReview: () => void;
  onExport: () => void;
}

export function DocumentCard({ upload, onRemove, onReview, onExport }: Props) {
  const job = useJob(upload.jobId);
  const done = job.data?.status === "succeeded";
  const document = useDocument(upload.documentId, done);

  const error: ApiErrorBody | null =
    upload.error ??
    (job.error ? errorBody(job.error) : null) ??
    job.data?.error ??
    (document.error ? errorBody(document.error) : null);
  // The engine cannot stop an analysis yet, so a document is removed once it settled.
  const settled = error !== null || document.data !== undefined;

  return (
    <Card variant="outlined" data-testid="document-card">
      <Stack direction="row" alignItems="center" spacing={1}>
        <Typography level="title-md" sx={{ flex: 1, wordBreak: "break-all" }}>
          {upload.name}
        </Typography>
        {document.data?.format && <Chip size="sm">{document.data.format.toUpperCase()}</Chip>}
        <Button
          size="sm"
          variant="plain"
          color="neutral"
          disabled={!settled}
          onClick={onRemove}
        >
          {t.document.remove}
        </Button>
      </Stack>
      {error !== null ? (
        <Alert color="danger" data-testid="document-error">
          {t.document.failed}: {errorText(error.code, error.message)}
        </Alert>
      ) : document.data ? (
        <Summary document={document.data} onReview={onReview} onExport={onExport} />
      ) : (
        <Stack spacing={0.5} data-testid="document-progress">
          <LinearProgress />
          <Typography level="body-sm">
            {t.document.stage[job.data?.stage ?? "queued"]}
          </Typography>
        </Stack>
      )}
    </Card>
  );
}

interface SummaryProps {
  document: DocumentView;
  onReview: () => void;
  onExport: () => void;
}

function Summary({ document, onReview, onExport }: SummaryProps) {
  const total = Object.values(document.found).reduce((a, b) => a + b, 0);
  const blocking = document.warnings.some((w) => w.blocking);
  return (
    <Stack spacing={1} data-testid="document-summary">
      {total === 0 ? (
        <Alert color="warning">{t.document.nothingFound}</Alert>
      ) : (
        <>
          <Typography level="body-md">
            {t.document.found(total)} ({t.document.pending(document.pending)}
            {document.suggestions > 0 && `, ${t.document.suggestions(document.suggestions)}`})
          </Typography>
          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            {Object.entries(document.found).map(([type, count]) => (
              <Chip key={type} size="sm" variant="soft">
                {entityName(type)}: {count}
              </Chip>
            ))}
          </Stack>
        </>
      )}
      {document.warnings.length > 0 && (
        <Alert color={blocking ? "danger" : "warning"} variant="soft">
          <Stack spacing={0.5}>
            <Typography level="title-sm">
              {t.document.warnings(document.warnings.length)}
              {blocking && ` — ${t.document.blocking}`}
            </Typography>
            {document.warnings.map((w, i) => (
              <Typography key={`${w.code}-${i}`} level="body-xs">
                {warningText(w)}
              </Typography>
            ))}
          </Stack>
        </Alert>
      )}
      <Stack direction="row" spacing={1}>
        <Button size="sm" disabled={document.status !== "ready"} onClick={onReview}>
          {t.document.review}
        </Button>
        <Button
          size="sm"
          variant="outlined"
          disabled={document.status !== "ready"}
          onClick={onExport}
        >
          {t.document.export}
        </Button>
      </Stack>
    </Stack>
  );
}
