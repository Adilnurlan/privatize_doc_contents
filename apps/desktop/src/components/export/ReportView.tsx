import Alert from "@mui/joy/Alert";
import Card from "@mui/joy/Card";
import Chip from "@mui/joy/Chip";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";

import type { DocumentReport, WarningKind } from "../../api/types";
import { entityName, t } from "../../strings";
import { warningText } from "../../warnings";

const KINDS: WarningKind[] = ["not_inspected", "limited", "attention", "changed"];
const KIND_COLOR = {
  not_inspected: "danger",
  limited: "warning",
  attention: "primary",
  changed: "neutral",
} as const;

function ByType({ counts }: { counts: Record<string, number> }) {
  return (
    <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
      {Object.entries(counts).map(([type, count]) => (
        <Chip key={type} size="sm" variant="soft">
          {entityName(type)}: {count}
        </Chip>
      ))}
    </Stack>
  );
}

/** The engine's report of the last export attempt. It holds no values and no names. */
export function ReportView({ report }: { report: DocumentReport }) {
  const v = report.verification;
  const passed = v?.passed === true && report.refused === null;
  const residual = v ? Object.keys(v.residual_by_type).length > 0 : false;
  const unreviewed = v ? Object.keys(v.unreviewed_by_type).length > 0 : false;
  return (
    <Card variant="outlined" data-testid="report">
      <Typography level="title-lg">{t.report.title}</Typography>
      <Alert color={passed ? "success" : "danger"} data-testid="report-verdict">
        {report.refused !== null
          ? t.report.refused
          : passed
            ? t.report.passed
            : t.report.notPassed}
      </Alert>
      {v !== null && !v.readable && <Typography color="danger">{t.report.unreadable}</Typography>}
      {residual && v !== null && (
        <Stack spacing={0.5}>
          <Typography level="title-sm" color="danger">{t.report.residual}</Typography>
          <ByType counts={v.residual_by_type} />
        </Stack>
      )}
      {unreviewed && v !== null && (
        <Stack spacing={0.5}>
          <Typography level="title-sm" color="danger">{t.report.unreviewed}</Typography>
          <ByType counts={v.unreviewed_by_type} />
        </Stack>
      )}

      {v !== null && v.areas_failed.length > 0 && (
        <Typography level="body-sm" color="danger" data-testid="areas-failed">
          {t.report.areasFailed(v.areas_failed.join(", "))}
        </Typography>
      )}

      <Typography level="body-sm">
        {t.report.review[report.human_review]} · {t.report.mode[report.mode]}
      </Typography>

      {Object.keys(report.replaced_by_type).length > 0 && (
        <Stack spacing={0.5}>
          <Typography level="title-sm">{t.report.replaced}</Typography>
          <ByType counts={report.replaced_by_type} />
        </Stack>
      )}
      <Typography level="body-sm">
        {[
          t.report.approved(report.approved),
          t.report.pendingRedacted(report.pending_redacted),
          t.report.rejected(report.rejected),
          report.areas > 0 ? t.report.areas(report.areas) : null,
          report.suggestions_kept > 0 ? t.report.suggestionsKept(report.suggestions_kept) : null,
        ]
          .filter(Boolean)
          .join(" · ")}
        {v !== null && v.kept_by_reviewer > 0 && ` · ${t.report.kept(v.kept_by_reviewer)}`}
      </Typography>
      <Typography level="body-sm">
        {t.report.inspected}:{" "}
        {[
          t.report.blocks(report.inspected.blocks),
          report.inspected.pages > 0 ? t.report.pages(report.inspected.pages) : null,
          report.inspected.sheets > 0 ? t.report.sheets(report.inspected.sheets) : null,
        ]
          .filter(Boolean)
          .join(", ")}
      </Typography>

      {KINDS.map((kind) => {
        const warnings = report.warnings.filter((w) => w.kind === kind);
        if (warnings.length === 0) return null;
        return (
          <Alert key={kind} color={KIND_COLOR[kind]} variant="soft" data-testid={`report-${kind}`}>
            <Stack spacing={0.5}>
              <Typography level="title-sm">{t.report.kinds[kind]}</Typography>
              {warnings.map((w, i) => (
                <Typography key={`${w.code}-${i}`} level="body-sm">
                  {warningText(w)}
                </Typography>
              ))}
            </Stack>
          </Alert>
        );
      })}

      <Typography level="body-xs">{t.report.statement}</Typography>
    </Card>
  );
}
