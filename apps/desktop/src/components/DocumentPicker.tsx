import Option from "@mui/joy/Option";
import Select from "@mui/joy/Select";

import { t } from "../strings";
import type { Upload } from "./DocumentCard";

interface Props {
  uploads: Upload[];
  documentId: string | null;
  onDocument: (id: string) => void;
}

/** This session's documents the engine accepted, by file name. */
export function DocumentPicker({ uploads, documentId, onDocument }: Props) {
  const choices = uploads.filter((u) => u.documentId !== null && u.error === null);
  if (choices.length === 0) return null;
  return (
    <Select
      size="sm"
      placeholder={t.review.document}
      value={documentId}
      onChange={(_, id) => id !== null && onDocument(id)}
      sx={{ minWidth: 260 }}
      aria-label={t.review.document}
    >
      {choices.map((u) => (
        <Option key={u.key} value={u.documentId}>{u.name}</Option>
      ))}
    </Select>
  );
}
