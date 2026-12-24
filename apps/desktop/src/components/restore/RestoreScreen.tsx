import Alert from "@mui/joy/Alert";
import Button from "@mui/joy/Button";
import Card from "@mui/joy/Card";
import CircularProgress from "@mui/joy/CircularProgress";
import Option from "@mui/joy/Option";
import Select from "@mui/joy/Select";
import Stack from "@mui/joy/Stack";
import Textarea from "@mui/joy/Textarea";
import Typography from "@mui/joy/Typography";
import { useState } from "react";

import { errorBody } from "../../api/client";
import { deleteMapping, restore, useMappings, useRefreshMappings } from "../../api/mappings";
import type { ApiErrorBody, MappingInfo, Restored } from "../../api/types";
import { errorText, t } from "../../strings";

// The engine's limit for a text to restore, in code points.
const MAX_TEXT = 400_000;

function date(iso: string): string {
  return new Date(iso).toLocaleDateString("ru-RU");
}

function label(mapping: MappingInfo): string {
  return mapping.readable
    ? t.restore.option(mapping.name, mapping.placeholders, date(mapping.expires))
    : `${date(mapping.created)} — ${t.restore.unreadable}`;
}

/** Put the originals back into an AI's answer. The result lives in this screen only. */
export function RestoreScreen() {
  const mappings = useMappings();
  const refresh = useRefreshMappings();
  const [chosen, setChosen] = useState<string | null>(null);
  const [answer, setAnswer] = useState("");
  const [result, setResult] = useState<Restored | null>(null);
  const [error, setError] = useState<ApiErrorBody | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const list = mappings.data ?? [];
  const current = list.find((m) => m.id === chosen) ?? null;
  const tooLong = [...answer].length > MAX_TEXT;

  const choose = (id: string | null) => {
    setChosen(id);
    setResult(null);
    setError(null);
    setConfirming(false);
    setNotice(null);
  };

  const run = () => {
    if (current === null) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    restore(current.id, answer).then(
      (restored) => setResult(restored),
      (failure: unknown) => {
        setResult(null);
        setError(errorBody(failure));
      },
    ).finally(() => setBusy(false));
  };

  const remove = () => {
    if (current === null) return;
    deleteMapping(current.id).then(
      () => {
        choose(null);
        setNotice(t.restore.deleted);
        void refresh();
      },
      (failure: unknown) => setError(errorBody(failure)),
    );
  };

  const copy = () => {
    if (result === null) return;
    navigator.clipboard.writeText(result.text).then(
      () => setNotice(t.restore.copied),
      () => setNotice(t.restore.copyFailed),
    );
  };

  if (mappings.error) {
    const { code, message } = errorBody(mappings.error);
    return <Alert color="danger">{errorText(code, message)}</Alert>;
  }

  return (
    <Stack spacing={2} sx={{ maxWidth: 880 }}>
      <Typography level="h3">{t.restore.title}</Typography>
      <Typography level="body-sm">{t.restore.intro}</Typography>
      {mappings.data === undefined ? (
        <CircularProgress size="sm" />
      ) : list.length === 0 ? (
        <Typography level="body-md" data-testid="restore-none">{t.restore.none}</Typography>
      ) : (
        <Card variant="outlined">
          <Typography level="title-sm">{t.restore.mapping}</Typography>
          <Stack direction="row" spacing={1} alignItems="center">
            <Select
              sx={{ flex: 1 }}
              placeholder={t.restore.choose}
              value={chosen}
              onChange={(_, value) => choose(value)}
              aria-label={t.restore.mapping}
            >
              {list.map((mapping) => (
                <Option key={mapping.id} value={mapping.id}>{label(mapping)}</Option>
              ))}
            </Select>
            {current !== null && !confirming && (
              <Button size="sm" variant="plain" color="danger" onClick={() => setConfirming(true)}>
                {t.restore.delete}
              </Button>
            )}
            {current !== null && confirming && (
              <>
                <Button size="sm" color="danger" onClick={remove}>{t.restore.deleteYes}</Button>
                <Button size="sm" variant="plain" onClick={() => setConfirming(false)}>
                  {t.settings.cancel}
                </Button>
              </>
            )}
          </Stack>
          <Typography level="title-sm">{t.restore.answer}</Typography>
          <Textarea
            minRows={6}
            maxRows={16}
            value={answer}
            placeholder={t.restore.answerPlaceholder}
            onChange={(event) => setAnswer(event.target.value)}
            slotProps={{ textarea: { "aria-label": t.restore.answer, spellCheck: false } }}
          />
          {tooLong && <Typography level="body-sm" color="danger">{t.restore.tooLong}</Typography>}
          <Stack direction="row">
            <Button
              disabled={current === null || !current.readable || answer.trim() === "" || tooLong}
              loading={busy}
              onClick={run}
            >
              {t.restore.run}
            </Button>
          </Stack>
        </Card>
      )}
      {notice !== null && <Alert color="neutral" data-testid="restore-notice">{notice}</Alert>}
      {error !== null && (
        <Alert color="danger" data-testid="restore-failed">{errorText(error.code, error.message)}</Alert>
      )}
      {result !== null && (
        <Card variant="outlined" data-testid="restore-result">
          <Typography level="title-md">{t.restore.result}</Typography>
          <Typography level="body-xs">{t.restore.resultHint}</Typography>
          <Textarea
            minRows={6}
            maxRows={20}
            value={result.text}
            readOnly
            slotProps={{ textarea: { "aria-label": t.restore.result, spellCheck: false } }}
          />
          <Typography level="body-sm">{t.restore.restored(result.restored)}</Typography>
          {result.unknown.length > 0 && (
            <Typography level="body-sm" color="warning" data-testid="restore-unknown">
              {t.restore.unknown}: {result.unknown.join(", ")}
            </Typography>
          )}
          {result.several_forms > 0 && (
            <Typography level="body-sm" color="warning">
              {t.restore.severalForms(result.several_forms)}
            </Typography>
          )}
          <Stack direction="row">
            <Button size="sm" variant="outlined" onClick={copy}>{t.restore.copy}</Button>
          </Stack>
        </Card>
      )}
    </Stack>
  );
}
