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
  currentStep?: ProcessingStep | null;
  attempts?: number;
  startedAt?: string | null;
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

export interface EmbedJob {
  docId: string;
  version: number;
  tenant: string;
  embeddingModel: string;
  chunksKey: string;
  chunkIds: string[];
  batchIndex: number;
  batchCount: number;
}

export interface FileProcessedEvent {
  docId: string;
  version: number;
  tenant: string;
  manifestKey: string;
  chunkCount: number;
  processedAt: string;
}

export type FileStatus =
  | "UPLOADING"
  | "REGISTERED"
  | "EXTRACTING"
  | "REDACTING"
  | "PROCESSED"
  | "INDEXING"
  | "INDEXED"
  | "QUARANTINED";

export interface IndexWriteJob {
  docId: string;
  version: number;
  tenant: string;
  embeddingModel: string;
  chunksKey: string;
  manifestKey: string;
  chunkIds: string[];
  batchIndex: number;
  batchCount: number;
}

export interface Manifest {
  docId: string;
  version: number;
  tenant: string;
  aclGroups: string[];
  docClass: "general" | "regulated" | "client";
  chunkCount: number;
  contentHashes: Record<string, string>;
}

export interface ProcessingJob {
  docId: string;
  version: number;
  tenant: string;
  step: ProcessingStep;
  sourceKey: string;
  attempt: number;
}

export type ProcessingStep =
  | "REGISTER"
  | "EXTRACT"
  | "REDACT"
  | "PROMOTE";

export type RetryRequest = Record<string, never>;

export interface RetryResponse {
  docId: string;
  version: number;
  status: FileStatus;
  currentStep?: ProcessingStep | null;
  attempts: number;
  updatedAt: string;
}

export interface StepDone {
  docId: string;
  version: number;
  step: ProcessingStep;
  outcome: "succeeded" | "failed";
  reasonCode?: string | null;
  outputKey?: string | null;
}
