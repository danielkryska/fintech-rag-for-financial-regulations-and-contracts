import type { DocumentStatus } from "../api/types";

const STATUS_CLASS: Record<DocumentStatus, string> = {
  UPLOADING: "status-badge status-badge--pending",
  REGISTERED: "status-badge status-badge--ok",
  EXTRACTING: "status-badge status-badge--busy",
  REDACTING: "status-badge status-badge--busy",
  PROCESSED: "status-badge status-badge--ok",
  INDEXING: "status-badge status-badge--busy",
  INDEXED: "status-badge status-badge--ok",
  QUARANTINED: "status-badge status-badge--danger",
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  return (
    <span className={STATUS_CLASS[status]} data-status={status}>
      {status}
    </span>
  );
}
