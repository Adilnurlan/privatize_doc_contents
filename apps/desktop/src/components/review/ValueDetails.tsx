import Button from "@mui/joy/Button";
import FormControl from "@mui/joy/FormControl";
import FormHelperText from "@mui/joy/FormHelperText";
import Input from "@mui/joy/Input";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { useEffect, useState } from "react";

import type { DetectedEntity } from "../../api/types";
import {
  MAX_REPLACEMENT,
  QR_CODE,
  replacementOf,
  replacementProblem,
  short,
  type ValueGroup,
} from "../../review/model";
import { t } from "../../strings";

interface Props {
  group: ValueGroup;
  current: DetectedEntity; // the occurrence being looked at
  busy: boolean;
  onReplace: (entities: DetectedEntity[], replacement: string) => void;
}

/** The selected value's replacement, spellings and how it was found. */
export function ValueDetails({ group, current, busy, onReplace }: Props) {
  const [editing, setEditing] = useState(false);
  const now = replacementOf(current);
  const [replacement, setReplacement] = useState(now);
  useEffect(() => {
    setReplacement(now);
    setEditing(false);
  }, [group.key, now]);
  const problem = replacementProblem(replacement, group.entities);

  return (
    <Stack spacing={0.5} sx={{ mt: 0.5 }} data-testid="value-details">
      {group.type === QR_CODE ? (
        <Typography level="body-xs">{t.review.codePainted}</Typography>
      ) : editing ? (
        <FormControl error={problem !== null}>
          <Input
            size="sm"
            value={replacement}
            autoFocus
            slotProps={{ input: { maxLength: MAX_REPLACEMENT + 1, "aria-label": t.review.replacement } }}
            onChange={(event) => setReplacement(event.target.value)}
          />
          <FormHelperText sx={{ fontSize: "xs" }}>
            {problem !== null ? t.review.problem[problem] : t.review.replacementHint}
          </FormHelperText>
          <Stack direction="row" spacing={1} sx={{ mt: 0.5 }}>
            <Button
              size="sm"
              disabled={busy || problem !== null || replacement === now}
              onClick={() => onReplace(group.entities, replacement)}
            >
              {t.review.saveReplacement}
            </Button>
            <Button size="sm" variant="plain" color="neutral" onClick={() => setEditing(false)}>
              {t.review.cancel}
            </Button>
          </Stack>
        </FormControl>
      ) : (
        <Stack direction="row" alignItems="center" flexWrap="wrap" useFlexGap columnGap={0.5}>
          <Typography level="body-xs" sx={{ overflowWrap: "anywhere" }}>
            {t.review.replacement}: <b data-testid="value-replacement">{now}</b>
          </Typography>
          <Button size="sm" variant="plain" disabled={busy} onClick={() => setEditing(true)}>
            {t.review.editReplacement}
          </Button>
          {current.replacement_override !== null && (
            <Button
              size="sm"
              variant="plain"
              color="neutral"
              disabled={busy}
              onClick={() => onReplace(group.entities, "")}
            >
              {t.review.resetReplacement}
            </Button>
          )}
        </Stack>
      )}
      {group.variants.length > 0 && (
        <Typography level="body-xs" sx={{ overflowWrap: "anywhere" }}>
          {t.review.variants(group.variants.slice(0, 8).map((v) => short(v)).join(", "), group.variants.length - 8)}
        </Typography>
      )}
      {group.type !== QR_CODE && (
        <Typography level="body-xs">
          {t.review.found(
            t.review.methods[current.detection_method] ?? current.detection_method,
            Math.round(current.score * 100),
          )}
        </Typography>
      )}
    </Stack>
  );
}
