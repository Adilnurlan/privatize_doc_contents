// Bodies of the engine's API (engine/api/schemas.py).

export type DocumentFormat = "text" | "csv" | "docx" | "xlsx" | "pdf";

export interface Health {
  status: string;
  version: string;
  offline: boolean;
  formats: DocumentFormat[];
  entity_types: string[];
  default_entity_types: string[];
}
