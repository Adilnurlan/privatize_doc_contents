import Box from "@mui/joy/Box";
import Button from "@mui/joy/Button";
import Card from "@mui/joy/Card";
import Checkbox from "@mui/joy/Checkbox";
import FormControl from "@mui/joy/FormControl";
import FormHelperText from "@mui/joy/FormHelperText";
import FormLabel from "@mui/joy/FormLabel";
import Input from "@mui/joy/Input";
import Radio from "@mui/joy/Radio";
import RadioGroup from "@mui/joy/RadioGroup";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { useQueryClient } from "@tanstack/react-query";
import { open } from "@tauri-apps/plugin-dialog";
import { useState } from "react";

import { errorBody } from "../../api/client";
import { installModels } from "../../api/engine";
import { deleteAllMappings, useRefreshMappings } from "../../api/mappings";
import type { Health } from "../../api/types";
import { modelLines } from "../../models";
import { inBrowser } from "../../platform";
import { OTHER } from "../../review/model";
import { categories, mappingDays, type Mode, type PendingPolicy, type Settings } from "../../settings";
import { entityName, errorText, t } from "../../strings";

interface Props {
  settings: Settings;
  onChange: (change: Partial<Settings>) => void;
  health: Health | null;
  types: string[]; // the categories a person can choose
  onEngineRestarted: () => void; // the engine forgot this session's documents
}

export function SettingsScreen({ settings, onChange, health, types, onEngineRestarted }: Props) {
  const [empty, setEmpty] = useState(false);
  const defaults = health?.default_entity_types ?? [];
  const chosen = new Set(categories(settings, defaults) ?? defaults);

  const toggle = (type: string, on: boolean) => {
    const next = types.filter((x) => (x === type ? on : chosen.has(x)));
    setEmpty(next.length === 0);
    if (next.length > 0) onChange({ entities: next, known: types });
  };

  return (
    <Stack spacing={2} sx={{ maxWidth: 760 }}>
      <Typography level="h3">{t.settings.title}</Typography>
      <Typography level="body-xs">{t.settings.saved}</Typography>

      <Card variant="outlined" data-testid="settings-categories">
        <Typography level="title-md">{t.settings.categories}</Typography>
        <Typography level="body-sm">{t.settings.categoriesHint}</Typography>
        <Box
          sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 2 }}
        >
          {types.map((type) => (
            <Checkbox
              key={type}
              label={entityName(type)}
              checked={chosen.has(type)}
              disabled={health === null}
              onChange={(event) => toggle(type, event.target.checked)}
            />
          ))}
        </Box>
        <Typography level="body-md">
          <b>{entityName(OTHER)}</b>: {t.settings.otherHint}
        </Typography>
        {empty && <Typography level="body-sm" color="danger">{t.settings.atLeastOne}</Typography>}
        <Stack direction="row">
          <Button
            size="sm"
            variant="plain"
            disabled={settings.entities === null}
            onClick={() => {
              setEmpty(false);
              onChange({ entities: null, known: null });
            }}
          >
            {t.settings.defaults}
          </Button>
        </Stack>
      </Card>

      <Card variant="outlined">
        <Typography level="title-md">{t.settings.mode}</Typography>
        <RadioGroup
          value={settings.mode}
          onChange={(event) => onChange({ mode: event.target.value as Mode })}
        >
          <Radio value="placeholder" label={t.settings.placeholder} />
          <Typography level="body-xs" sx={{ ml: 3.5 }}>{t.settings.placeholderHint}</Typography>
          <Radio value="blackout" label={t.settings.blackout} />
          <Typography level="body-xs" sx={{ ml: 3.5 }}>{t.settings.blackoutHint}</Typography>
        </RadioGroup>
      </Card>

      <Card variant="outlined">
        <Typography level="title-md">{t.settings.pending}</Typography>
        <RadioGroup
          value={settings.pending}
          onChange={(event) => onChange({ pending: event.target.value as PendingPolicy })}
        >
          <Radio value="redact" label={t.settings.redact} />
          <Typography level="body-xs" sx={{ ml: 3.5 }}>{t.settings.redactHint}</Typography>
          <Radio value="fail" label={t.settings.fail} />
          <Typography level="body-xs" sx={{ ml: 3.5 }}>{t.settings.failHint}</Typography>
        </RadioGroup>
      </Card>

      <Mappings settings={settings} onChange={onChange} health={health} />

      <Models health={health} onEngineRestarted={onEngineRestarted} />

      <Card variant="soft">
        <Typography level="title-md">{t.settings.languages}</Typography>
        <Typography level="body-sm">{t.settings.languagesText}</Typography>
        <Typography level="title-md">{t.settings.storage}</Typography>
        <Typography level="body-sm">{inBrowser ? t.web.storage : t.settings.storageText}</Typography>
        <Typography level="title-md">{t.settings.custom}</Typography>
        <Typography level="body-sm">{t.settings.customText}</Typography>
      </Card>
    </Stack>
  );
}

interface MappingsProps {
  settings: Settings;
  onChange: (change: Partial<Settings>) => void;
  health: Health | null;
}

function Mappings({ settings, onChange, health }: MappingsProps) {
  const refresh = useRefreshMappings();
  const [text, setText] = useState(String(settings.mappingDays));
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const valid = /^\d{1,3}$/.test(text) && mappingDays(Number(text)) !== null;

  const deleteAll = () => {
    setBusy(true);
    deleteAllMappings()
      .then(
        (n) => setResult({ ok: true, text: t.settings.deleted(n) }),
        (error: unknown) => {
          const { code, message } = errorBody(error);
          setResult({ ok: false, text: errorText(code, message) });
        },
      )
      .finally(() => {
        setBusy(false);
        setConfirming(false);
        void refresh();
      });
  };

  return (
    <Card variant="outlined" data-testid="settings-mappings">
      <Typography level="title-md">{t.settings.mappings}</Typography>
      <Typography level="body-sm">{t.settings.mappingsText}</Typography>
      {health !== null && (
        <Typography level="body-xs">{t.settings.keyStore(health.key_store)}</Typography>
      )}
      <FormControl error={!valid} sx={{ maxWidth: 320 }}>
        <FormLabel>{t.settings.mappingDays}</FormLabel>
        <Input
          type="number"
          value={text}
          slotProps={{ input: { min: 1, max: 365, step: 1 } }}
          onChange={(event) => {
            const value = event.target.value;
            setText(value);
            const n = /^\d{1,3}$/.test(value) ? mappingDays(Number(value)) : null;
            if (n !== null) onChange({ mappingDays: n });
          }}
        />
        <FormHelperText>
          {valid ? t.settings.mappingDaysHint : t.settings.mappingDaysInvalid}
        </FormHelperText>
      </FormControl>
      <Stack direction="row" spacing={1}>
        {confirming ? (
          <Stack spacing={1}>
            <Typography level="body-sm" color="danger">{t.settings.deleteAllConfirm}</Typography>
            <Stack direction="row" spacing={1}>
              <Button size="sm" color="danger" loading={busy} onClick={deleteAll}>
                {t.settings.deleteAllYes}
              </Button>
              <Button size="sm" variant="plain" disabled={busy} onClick={() => setConfirming(false)}>
                {t.settings.cancel}
              </Button>
            </Stack>
          </Stack>
        ) : (
          <Button
            size="sm"
            variant="outlined"
            color="danger"
            disabled={health === null}
            onClick={() => {
              setResult(null);
              setConfirming(true);
            }}
          >
            {t.settings.deleteAll}
          </Button>
        )}
      </Stack>
      {result !== null && (
        <Typography
          level="body-sm"
          color={result.ok ? "success" : "danger"}
          data-testid="settings-mappings-result"
        >
          {result.text}
        </Typography>
      )}
    </Card>
  );
}

interface ModelsProps {
  health: Health | null;
  onEngineRestarted: () => void;
}

function Models({ health, onEngineRestarted }: ModelsProps) {
  const queries = useQueryClient();
  const [chosen, setChosen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  const choose = async () => {
    setResult(null);
    const path = await open({
      title: t.models.dialogTitle,
      multiple: false,
      directory: false,
      filters: [{ name: t.models.filterName, extensions: ["tar"] }],
    });
    if (path !== null) setChosen(path);
  };

  const install = (path: string) => {
    setBusy(true);
    installModels(path)
      .then(
        () => setResult({ ok: true, text: t.models.installed }),
        (error: unknown) => setResult({ ok: false, text: t.models.failed(String(error)) }),
      )
      .finally(() => {
        setBusy(false);
        setChosen(null);
        // Restarted or not, what the window knew of the engine is asked for again.
        onEngineRestarted();
        void queries.invalidateQueries();
      });
  };

  return (
    <Card variant="outlined" data-testid="settings-models">
      <Typography level="title-md">{t.models.title}</Typography>
      <Typography level="body-sm">{inBrowser ? t.web.modelsText : t.models.text}</Typography>
      {health !== null &&
        modelLines(health.models).map((line) => (
          <Typography key={line.text} level="body-sm" color={line.color}>
            {line.text}
          </Typography>
        ))}
      {inBrowser ? (
        <Stack spacing={0.5}>
          <Typography level="body-sm">{t.web.models}</Typography>
          <Typography level="body-sm" sx={{ fontFamily: "code" }}>{t.web.modelsCommand}</Typography>
        </Stack>
      ) : chosen !== null ? (
        <Stack spacing={1}>
          <Typography level="body-sm">{t.models.confirm}</Typography>
          <Stack direction="row" spacing={1}>
            <Button size="sm" loading={busy} onClick={() => install(chosen)}>
              {t.models.confirmYes}
            </Button>
            <Button size="sm" variant="plain" disabled={busy} onClick={() => setChosen(null)}>
              {t.settings.cancel}
            </Button>
          </Stack>
          {busy && <Typography level="body-xs">{t.models.installing}</Typography>}
        </Stack>
      ) : (
        <Stack direction="row">
          <Button size="sm" variant="outlined" disabled={health === null} onClick={() => void choose()}>
            {t.models.install}
          </Button>
        </Stack>
      )}
      {result !== null && (
        <Typography
          level="body-sm"
          color={result.ok ? "success" : "danger"}
          data-testid="settings-models-result"
        >
          {result.text}
        </Typography>
      )}
    </Card>
  );
}
