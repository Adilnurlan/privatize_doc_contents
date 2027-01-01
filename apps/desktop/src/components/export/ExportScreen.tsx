import Alert from "@mui/joy/Alert";
import Button from "@mui/joy/Button";
import Card from "@mui/joy/Card";
import Checkbox from "@mui/joy/Checkbox";
import CircularProgress from "@mui/joy/CircularProgress";
import LinearProgress from "@mui/joy/LinearProgress";
import Radio from "@mui/joy/Radio";
import RadioGroup from "@mui/joy/RadioGroup";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { useQueryClient } from "@tanstack/react-query";
import { save } from "@tauri-apps/plugin-dialog";
import { useEffect, useState } from "react";

import { download } from "../../api/browser";
import { errorBody } from "../../api/client";
import { redact, useDocument, useJob, useReport } from "../../api/documents";
import { useEntities } from "../../api/review";
import type { ApiErrorBody } from "../../api/types";
import { extension, suggestedOutput } from "../../paths";
import { inBrowser } from "../../platform";
import { counts } from "../../review/model";
import type { Mode, PendingPolicy, Settings } from "../../settings";
import { errorText, t } from "../../strings";
import { warningText } from "../../warnings";
import type { Upload } from "../DocumentCard";
import { DocumentPicker } from "../DocumentPicker";
import { ReportView } from "./ReportView";

interface Props {
  uploads: Upload[];
  documentId: string | null;
  onDocument: (id: string) => void;
  onReview: (id: string) => void;
  settings: Settings;
}

export function ExportScreen({ uploads, documentId, onDocument, onReview, settings }: Props) {
  const upload = uploads.find((u) => u.documentId === documentId) ?? null;
  return (
    <Stack spacing={2} sx={{ maxWidth: 880 }}>
      <Stack direction="row" spacing={2} alignItems="center">
        <Typography level="h3" sx={{ flex: 1 }}>{t.export.title}</Typography>
        <DocumentPicker uploads={uploads} documentId={documentId} onDocument={onDocument} />
      </Stack>
      {documentId === null || upload === null ? (
        <Typography level="body-md">{t.export.noDocument}</Typography>
      ) : (
        <Export
          key={documentId}
          documentId={documentId}
          source={upload.path}
          settings={settings}
          onReview={() => onReview(documentId)}
        />
      )}
    </Stack>
  );
}

interface ExportProps {
  documentId: string;
  source: string;
  settings: Settings;
  onReview: () => void;
}

function Export({ documentId, source, settings, onReview }: ExportProps) {
  const queries = useQueryClient();
  const document = useDocument(documentId, true);
  const ready = document.data?.status === "ready";
  const entities = useEntities(ready ? documentId : null);

  const [mode, setMode] = useState<Mode>(settings.mode);
  const [pending, setPending] = useState<PendingPolicy>(settings.pending);
  const [allowUnsupported, setAllowUnsupported] = useState(false);
  // Off by default: a mapping is kept only when the person asks for it (ADR 0022).
  const [saveMapping, setSaveMapping] = useState(false);
  // In a browser only the name is ours: the browser decides where files go.
  const [output, setOutput] = useState<string | null>(inBrowser ? suggestedOutput(source) : null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [refused, setRefused] = useState<ApiErrorBody | null>(null);
  // In a browser the output is not saved yet when the export ends. It is offered only while
  // the screen shows the settings it was made with.
  const shown = JSON.stringify([mode, pending, allowUnsupported]);
  const [madeWith, setMadeWith] = useState(shown);

  const job = useJob(jobId);
  const running = jobId !== null && (job.data === undefined || job.data.stage !== "done");
  const finished = job.data?.stage === "done";
  // A decision made after an export makes its report stale: the engine drops it.
  const hasReport = finished || document.data?.has_report === true;
  const report = useReport(documentId, jobId, hasReport);

  // The engine puts the document back to "ready" when the export ends.
  useEffect(() => {
    if (!finished) return;
    void queries.invalidateQueries({ queryKey: ["document", documentId] });
    void queries.invalidateQueries({ queryKey: ["mappings"] });
  }, [finished, documentId, queries]);

  if (document.error) {
    const { code, message } = errorBody(document.error);
    return <Alert color="danger">{errorText(code, message)}</Alert>;
  }
  if (document.data === undefined || (ready && entities.data === undefined)) {
    return <CircularProgress size="sm" />;
  }

  const tally = counts(entities.data ?? []);
  const blocking = document.data.warnings.filter((w) => w.blocking);
  const sameAsSource = output !== null && output === source;
  const blocked =
    !ready ||
    output === null ||
    sameAsSource ||
    running ||
    (pending === "fail" && tally.pending > 0) ||
    (blocking.length > 0 && !allowUnsupported);

  const choose = async () => {
    const ext = extension(source);
    const chosen = await save({
      title: t.export.saveTitle,
      defaultPath: output ?? suggestedOutput(source),
      filters: ext === "" ? [] : [{ name: ext.toUpperCase(), extensions: [ext] }],
    });
    if (chosen !== null) setOutput(chosen);
  };

  const run = () => {
    if (output === null) return;
    setRefused(null);
    setMadeWith(shown);
    // The system's save dialog has asked before replacing an existing file.
    redact(documentId, {
      output_path: output,
      mode,
      pending,
      allow_unsupported: allowUnsupported,
      overwrite: true,
      save_mapping: saveMapping && mode === "placeholder",
      mapping_days: settings.mappingDays,
    }).then(
      (accepted) => setJobId(accepted.job_id),
      (error: unknown) => setRefused(errorBody(error)),
    );
  };

  const fetchOutput = () => {
    setRefused(null);
    download(documentId, output ?? suggestedOutput(source)).catch((error: unknown) =>
      setRefused(errorBody(error)),
    );
  };

  const failure = refused ?? job.data?.error ?? (job.error ? errorBody(job.error) : null);
  const written =
    job.data?.status === "succeeded" &&
    job.data.written === true &&
    (!inBrowser || madeWith === shown);

  return (
    <Stack spacing={2}>
      <Card variant="outlined" data-testid="export-state">
        <Typography level="title-md">{t.export.state}</Typography>
        {tally.pending === 0 ? (
          <Typography level="body-sm">{t.export.allReviewed}</Typography>
        ) : (
          <Typography level="body-sm" color={pending === "fail" ? "danger" : "warning"}>
            {pending === "fail" ? t.export.pendingFail(tally.pending) : t.export.pendingRedact(tally.pending)}
          </Typography>
        )}
        {tally.suggestions > 0 && (
          <Typography level="body-sm">{t.export.suggestionsKept(tally.suggestions)}</Typography>
        )}
        <Stack direction="row">
          <Button size="sm" variant="plain" onClick={onReview}>{t.export.review}</Button>
        </Stack>
      </Card>

      {blocking.length > 0 && (
        <Alert color="danger" variant="soft">
          <Stack spacing={1}>
            <Typography level="title-sm">{t.export.blocking}</Typography>
            {blocking.map((w, i) => (
              <Typography key={`${w.code}-${i}`} level="body-sm">{warningText(w)}</Typography>
            ))}
            <Checkbox
              label={t.export.allowUnsupported}
              checked={allowUnsupported}
              onChange={(event) => setAllowUnsupported(event.target.checked)}
            />
            <Typography level="body-xs">{t.export.allowHint}</Typography>
          </Stack>
        </Alert>
      )}

      <Card variant="outlined">
        <Stack direction="row" spacing={4} flexWrap="wrap" useFlexGap>
          <Stack spacing={1}>
            <Typography level="title-sm">{t.export.mode}</Typography>
            <RadioGroup value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
              <Radio value="placeholder" label={t.settings.placeholder} />
              <Radio value="blackout" label={t.settings.blackout} />
            </RadioGroup>
          </Stack>
          <Stack spacing={1}>
            <Typography level="title-sm">{t.export.pending}</Typography>
            <RadioGroup value={pending} onChange={(e) => setPending(e.target.value as PendingPolicy)}>
              <Radio value="redact" label={t.settings.redact} />
              <Radio value="fail" label={t.settings.fail} />
            </RadioGroup>
          </Stack>
        </Stack>
        <Stack spacing={0.5}>
          <Checkbox
            label={t.export.saveMapping}
            checked={saveMapping && mode === "placeholder"}
            disabled={mode !== "placeholder" || running}
            onChange={(event) => setSaveMapping(event.target.checked)}
          />
          <Typography level="body-xs" sx={{ ml: 3.5 }}>
            {mode === "placeholder"
              ? t.export.saveMappingHint(settings.mappingDays)
              : t.export.saveMappingBlackout}
          </Typography>
        </Stack>
        {inBrowser ? (
          <Typography level="body-sm" sx={{ wordBreak: "break-word" }} data-testid="export-output">
            {t.web.output(output ?? "")}
          </Typography>
        ) : (
          <>
            <Typography level="title-sm">{t.export.output}</Typography>
            <Stack direction="row" spacing={1} alignItems="center">
              <Typography
                level="body-sm"
                sx={{ flex: 1, wordBreak: "break-all" }}
                data-testid="export-output"
              >
                {output ?? t.export.notChosen}
              </Typography>
              <Button size="sm" variant="outlined" disabled={running} onClick={() => void choose()}>
                {t.export.choose}
              </Button>
            </Stack>
          </>
        )}
        {sameAsSource && <Typography level="body-sm" color="danger">{t.export.sameFile}</Typography>}
        <Stack direction="row">
          <Button disabled={blocked} loading={running} onClick={run}>{t.export.run}</Button>
        </Stack>
        {running && (
          <Stack spacing={0.5}>
            <LinearProgress />
            <Typography level="body-sm">
              {t.export.stage[job.data?.stage ?? "queued"] ?? job.data?.stage}
            </Typography>
          </Stack>
        )}
      </Card>

      {written && (
        <Alert color="success" data-testid="export-done">
          <Stack spacing={0.5}>
            <Typography level="title-sm">{inBrowser ? t.web.done : t.export.done}: {output}</Typography>
            <Typography level="body-sm">{t.export.doneHint}</Typography>
            {job.data?.mapping_id != null && (
              <Typography level="body-sm" data-testid="export-mapping">
                {t.export.mappingSaved}
              </Typography>
            )}
            {allowUnsupported && blocking.length > 0 && (
              <Typography level="body-sm" color="danger">{t.export.doneUnsupported}</Typography>
            )}
            {inBrowser && (
              <Stack direction="row" sx={{ pt: 0.5 }}>
                <Button size="sm" color="success" onClick={fetchOutput}>{t.web.download}</Button>
              </Stack>
            )}
          </Stack>
        </Alert>
      )}
      {failure !== null && !running && (
        <Alert color="danger" data-testid="export-failed">
          {inBrowser ? t.web.failed : t.export.failed}: {errorText(failure.code, failure.message)}
        </Alert>
      )}
      {hasReport && report.data !== undefined && <ReportView report={report.data} />}
    </Stack>
  );
}
