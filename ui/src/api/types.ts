// Generated from backend/src/rag/contracts/schemas. Do not edit by hand.

export interface AnswerPrompt {
  system: string;
  question: string;
  passages: PromptPassage[];
  allowedKeys: string[];
}

export interface AnswerRequested {
  outcome: "ready" | "insufficientContext" | "denied";
  msgId: string;
  userId: string;
  tenant: string;
  mode: "normal" | "retrievalOnly";
  evaluation?: boolean;
  riskTier: "low" | "standard";
  riskReasons?: string[] | null;
  classifierVersion?: string | null;
  evidenceVersion?: string | null;
  privateTenant: boolean;
  prompt?: AnswerPrompt | null;
  citationMap?: Record<string, string> | null;
  piiBlock?: Record<string, string> | null;
  reasonCode?: string | null;
  hint?: string | null;
}

export interface ChatTurn {
  role: "user" | "assistant";
  text: string;
}

export interface ChunkPassage {
  chunkId: string;
  docId: string;
  title: string;
  pageStart: number;
  pageEnd: number;
  text: string;
}

export interface ContextRequested {
  outcome: "results" | "insufficientContext" | "denied";
  msgId: string;
  userId: string;
  tenant: string;
  mode: "normal" | "retrievalOnly";
  evaluation: boolean;
  entitlements: Entitlements;
  piiBlock: string;
  provisionalTier?: ProvisionalTier | null;
  standaloneQuestion?: string | null;
  passages?: RankedPassage[] | null;
  search?: SearchInfo | null;
  reasonCode?: string | null;
  hint?: string | null;
}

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

export interface Entitlements {
  roles: string[];
  scopes: string[];
  groups: string[];
  classes: ("general" | "regulated" | "client")[];
}

export interface Feedback {
  msgId: string;
  rating: "up" | "down";
  reasonCode?: string | null;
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

export interface GuardResult {
  label: "clean" | "stripped" | "blocked";
  reasonCode?: string | null;
}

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

export interface PreparedQueryMessage {
  outcome: "prepared" | "denied";
  msgId: string;
  userId: string;
  tenant: string;
  entitlements: Entitlements;
  mode: "normal" | "retrievalOnly";
  evaluation: boolean;
  piiBlock: string;
  fileIds?: string[] | null;
  standaloneQuestion?: string | null;
  bm25Query?: string | null;
  embeddingText?: string | null;
  entityIds?: string[] | null;
  glossaryVersion?: number | null;
  provisionalTier?: ProvisionalTier | null;
  guard?: GuardResult | null;
  reasonCode?: string | null;
  hint?: string | null;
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

export interface PromptPassage {
  n: number;
  chunkId: string;
  title: string;
  pageStart: number;
  pageEnd: number;
  text: string;
}

export interface ProvisionalTier {
  tier: "low" | "standard";
  reasons: string[];
  confidence: number;
  classifierVersion?: string | null;
}

export interface QueryMessage {
  msgId: string;
  userId: string;
  tenant: string;
  entitlements: Entitlements;
  mode: "normal" | "retrievalOnly";
  evaluation: boolean;
  question: string;
  chatContext: ChatTurn[];
  entityIds: string[];
  redactionCounts: Record<string, number>;
  piiBlock: string;
  fileIds?: string[];
}

export interface QuestionAccepted {
  msgId: string;
  streamUrl: string;
}

export interface QuestionRequest {
  question: string;
  chatContext: ChatTurn[];
  fileIds?: string[];
}

export interface RankedPassage {
  chunkId: string;
  parentId: string;
  rank: number;
  score: number;
  foundBy: ("bm25" | "dense")[];
}

export type RetryRequest = Record<string, never>;

export interface RetryResponse {
  docId: string;
  version: number;
  status: FileStatus;
  currentStep?: ProcessingStep | null;
  attempts: number;
  updatedAt: string;
}

export interface SearchFilters {
  tenant: string;
  aclGroups: string[];
  docClass?: "general" | "regulated" | "client" | null;
  docIds?: string[] | null;
}

export interface SearchInfo {
  filters: SearchFilters;
  rerank: "applied" | "fallback" | "none";
  rewritten: boolean;
  top1: number;
  margin: number;
  degraded?: ("RERANK_FALLBACK" | "RERANK_DOWN" | "ONE_RETRIEVER")[] | null;
}

export interface StepDone {
  docId: string;
  version: number;
  step: ProcessingStep;
  outcome: "succeeded" | "failed";
  reasonCode?: string | null;
  outputKey?: string | null;
}

export interface StreamEvent {
  msgId: string;
  seq: number;
  type: "status" | "token" | "citation" | "final" | "error";
  status?: string | null;
  text?: string | null;
  n?: number | null;
  chunkId?: string | null;
  outcome?: StreamOutcome | null;
  usage?: StreamUsage | null;
  code?: string | null;
  message?: string | null;
}

export type StreamOutcome =
  | "answered"
  | "retrievalOnly"
  | "insufficientContext"
  | "cancelled"
  | "denied"
  | "failed";

export interface StreamUsage {
  tokensIn: number;
  tokensOut: number;
  model: string;
  costUsd?: number | null;
}
