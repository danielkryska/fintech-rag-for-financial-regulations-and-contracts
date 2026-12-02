// Generated from backend/src/rag/contracts/schemas. Do not edit by hand.

export interface DocumentArchiveRequest {
  reasonCode?: string;
}

export interface DocumentCreateRequest {
  filename: string;
  sizeBytes: number;
  sha256: string;
  mime: "application/pdf";
  aclGroups: string[];
  docClass: "general" | "regulated" | "client";
}

export interface DocumentCreateResponse {
  docId: string;
  version: number;
  uploadUrl: string;
}

export interface DocumentGet {
  docId: string;
  version: number;
  filename: string;
  sizeBytes: number;
  sha256: string;
  mime: string;
  aclGroups: string[];
  docClass: "general" | "regulated" | "client";
  tenant: string;
  status: DocumentStatus;
  archived: boolean;
  reasonCode?: string | null;
  currentStep?: string | null;
  updatedAt: string;
  uploaderId: string;
}

export interface DocumentList {
  items: DocumentGet[];
  total: number;
}

export interface DocumentSearchQuery {
  q?: string;
  status?: DocumentStatus;
}

export type DocumentStatus =
  | "UPLOADING"
  | "REGISTERED"
  | "EXTRACTING"
  | "REDACTING"
  | "PROCESSED"
  | "INDEXING"
  | "INDEXED"
  | "QUARANTINED";

export interface DocumentUpdateRequest {
  filename?: string;
  docClass?: "general" | "regulated" | "client";
  aclGroups?: string[];
}
