import type { DocumentGet, DocumentStatus, ProcessingStep } from "../api/types";

const FINAL_STATUSES: ReadonlySet<DocumentStatus> = new Set([
  "PROCESSED",
  "INDEXED",
  "QUARANTINED",
]);

export function isFinalStatus(status: DocumentStatus): boolean {
  return FINAL_STATUSES.has(status);
}

export function statusMeaning(status: DocumentStatus): string | null {
  switch (status) {
    case "PROCESSED":
      return "Ready";
    case "INDEXING":
    case "INDEXED":
      return "Searchable";
    case "QUARANTINED":
      return "Needs attention";
    default:
      return null;
  }
}

const STEP_LABELS: Record<ProcessingStep, string> = {
  REGISTER: "Registering",
  EXTRACT: "Extracting text",
  REDACT: "Redacting",
  PROMOTE: "Publishing",
};

export function stepLabel(step: ProcessingStep | null | undefined): string {
  return step ? STEP_LABELS[step] : "—";
}

const REASONS: Record<string, string> = {
  UNSUPPORTED_FORMAT_V1: "Only PDF files are accepted.",
  PDF_ENCRYPTED: "The PDF is encrypted.",
  OCR_REQUIRED_V1: "The PDF is scanned and needs OCR, which v1 does not support.",
  PDF_UNREADABLE_V1: "The PDF could not be read.",
  OBJECT_MISSING: "The source file is missing.",
  REGISTRATION_MISMATCH: "The upload did not match the registered file.",
  PII_STAGE_UNSUPPORTED: "The redaction stage is not available.",
  CHUNKS_UNREADABLE_V1: "The processed chunks could not be read.",
  DOCUMENT_METADATA_MISSING: "The document metadata is missing.",
};

function humanizeReasonCode(code: string): string {
  const words = code
    .replace(/_v\d+$/i, "")
    .toLowerCase()
    .replace(/_/g, " ")
    .trim();
  if (!words) {
    return code;
  }
  return `${words.charAt(0).toUpperCase()}${words.slice(1)}.`;
}

export function describeReason(
  reasonCode: string | null | undefined,
): string | null {
  if (!reasonCode) {
    return null;
  }
  return REASONS[reasonCode] ?? humanizeReasonCode(reasonCode);
}

function updatedAtMillis(value: string): number {
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? 0 : parsed;
}

export function sortDocuments(documents: DocumentGet[]): DocumentGet[] {
  return [...documents].sort((left, right) => {
    const byUpdatedAt =
      updatedAtMillis(right.updatedAt) - updatedAtMillis(left.updatedAt);
    if (byUpdatedAt !== 0) {
      return byUpdatedAt;
    }
    const byDocId = left.docId.localeCompare(right.docId);
    if (byDocId !== 0) {
      return byDocId;
    }
    return left.version - right.version;
  });
}
