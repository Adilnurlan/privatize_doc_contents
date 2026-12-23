import Button from "@mui/joy/Button";
import Card from "@mui/joy/Card";
import Checkbox from "@mui/joy/Checkbox";
import Radio from "@mui/joy/Radio";
import RadioGroup from "@mui/joy/RadioGroup";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { useState } from "react";

import type { Health } from "../../api/types";
import type { Mode, PendingPolicy, Settings } from "../../settings";
import { entityName, t } from "../../strings";

interface Props {
  settings: Settings;
  onChange: (change: Partial<Settings>) => void;
  health: Health | null;
  types: string[]; // the categories a person can choose
}

export function SettingsScreen({ settings, onChange, health, types }: Props) {
  const [empty, setEmpty] = useState(false);
  const chosen = new Set(settings.entities ?? health?.default_entity_types ?? []);

  const toggle = (type: string, on: boolean) => {
    const next = types.filter((x) => (x === type ? on : chosen.has(x)));
    setEmpty(next.length === 0);
    if (next.length > 0) onChange({ entities: next });
  };

  return (
    <Stack spacing={2} sx={{ maxWidth: 760 }}>
      <Typography level="h3">{t.settings.title}</Typography>
      <Typography level="body-xs">{t.settings.saved}</Typography>

      <Card variant="outlined" data-testid="settings-categories">
        <Typography level="title-md">{t.settings.categories}</Typography>
        <Typography level="body-sm">{t.settings.categoriesHint}</Typography>
        <Stack direction="row" flexWrap="wrap" useFlexGap spacing={2}>
          {types.map((type) => (
            <Checkbox
              key={type}
              label={entityName(type)}
              checked={chosen.has(type)}
              disabled={health === null}
              onChange={(event) => toggle(type, event.target.checked)}
              sx={{ minWidth: 200 }}
            />
          ))}
        </Stack>
        {empty && <Typography level="body-sm" color="danger">{t.settings.atLeastOne}</Typography>}
        <Stack direction="row">
          <Button
            size="sm"
            variant="plain"
            disabled={settings.entities === null}
            onClick={() => {
              setEmpty(false);
              onChange({ entities: null });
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

      <Card variant="soft">
        <Typography level="title-md">{t.settings.languages}</Typography>
        <Typography level="body-sm">{t.settings.languagesText}</Typography>
        <Typography level="title-md">{t.settings.storage}</Typography>
        <Typography level="body-sm">{t.settings.storageText}</Typography>
        <Typography level="title-md">{t.settings.custom}</Typography>
        <Typography level="body-sm">{t.settings.customText}</Typography>
      </Card>
    </Stack>
  );
}
