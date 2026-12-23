import Button from "@mui/joy/Button";
import Card from "@mui/joy/Card";
import Input from "@mui/joy/Input";
import Option from "@mui/joy/Option";
import Select from "@mui/joy/Select";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { useState } from "react";

import { errorBody } from "../../api/client";
import { useAddManual } from "../../api/review";
import { entityName, errorText, t } from "../../strings";

interface Props {
  documentId: string;
  types: string[];
  value: string;
  onValue: (value: string) => void;
}

/** Mark a value the detection missed: every exact occurrence becomes a detection. */
export function ManualEntity({ documentId, types, value, onValue }: Props) {
  const [type, setType] = useState(types.includes("PERSON") ? "PERSON" : (types[0] ?? ""));
  const add = useAddManual(documentId);

  const submit = () => {
    const trimmed = value.trim();
    if (trimmed === "" || type === "") return;
    add.mutate({ value: trimmed, entity_type: type });
  };

  return (
    <Card variant="outlined" size="sm" data-testid="manual-entity">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Stack spacing={0.5}>
          <Typography level="title-sm">{t.review.manual.title}</Typography>
          <Stack direction="row" spacing={1}>
            <Input
              size="sm"
              value={value}
              placeholder={t.review.manual.value}
              sx={{ flex: 1 }}
              slotProps={{ input: { maxLength: 500, "aria-label": t.review.manual.value } }}
              onChange={(event) => {
                add.reset();
                onValue(event.target.value);
              }}
            />
            <Select
              size="sm"
              value={type}
              onChange={(_, next) => next !== null && setType(next)}
              sx={{ minWidth: 170 }}
              aria-label={t.review.manual.type}
            >
              {types.map((name) => (
                <Option key={name} value={name}>{entityName(name)}</Option>
              ))}
            </Select>
            <Button
              size="sm"
              type="submit"
              loading={add.isPending}
              disabled={value.trim() === "" || type === ""}
            >
              {t.review.manual.add}
            </Button>
          </Stack>
          {add.isSuccess ? (
            <Typography level="body-xs" color={add.data > 0 ? "success" : "warning"}>
              {add.data > 0 ? t.review.manual.added(add.data) : t.review.manual.none}
            </Typography>
          ) : add.isError ? (
            <Typography level="body-xs" color="danger">
              {errorText(errorBody(add.error).code, errorBody(add.error).message)}
            </Typography>
          ) : (
            <Typography level="body-xs">{t.review.manual.hint}</Typography>
          )}
        </Stack>
      </form>
    </Card>
  );
}
