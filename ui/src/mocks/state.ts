import type {
  DocumentArchiveRequest,
  DocumentCreateRequest,
  DocumentCreateResponse,
  DocumentGet,
  DocumentStatus,
  DocumentUpdateRequest,
  ProcessingStep,
  RetryResponse,
} from "../api/types";
import { toStringArray } from "../auth/claims";

export interface MockClaims {
  sub: string;
  tenant: string;
  groups: string[];
  roles: string[];
}

const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
const DOC_CLASSES = ["general", "regulated", "client"] as const;
const SHA256_PATTERN = /^[a-f0-9]{64}$/;

function seedDocuments(): DocumentGet[] {
  const base = {
    version: 1,
    sizeBytes: 123456,
    sha256: "a".repeat(64),
    mime: "application/pdf",
    tenant: "acme",
    archived: false,
    reasonCode: null,
    currentStep: null,
  } satisfies Partial<DocumentGet>;

  return [
    {
      ...base,
      docId: "0192f3a4-5b6c-7d8e-9f00-112233445566",
      filename: "policy-2026-01.pdf",
      aclGroups: ["/acme/geneva"],
      docClass: "regulated",
      status: "REGISTERED",
      updatedAt: "2026-12-01T09:00:00Z",
      uploaderId: "rita",
    },
    {
      ...base,
      docId: "0192f3a4-5b6c-7d8e-9f00-112233445577",
      filename: "geneva-client-list.pdf",
      aclGroups: ["/acme/geneva"],
      docClass: "client",
      status: "INDEXED",
      updatedAt: "2026-12-01T10:00:00Z",
      uploaderId: "rita",
    },
    {
      ...base,
      docId: "0192f3a4-5b6c-7d8e-9f00-112233445599",
      filename: "capital-requirements-2026.pdf",
      aclGroups: ["/acme/geneva"],
      docClass: "regulated",
      status: "INDEXED",
      updatedAt: "2026-12-01T10:30:00Z",
      uploaderId: "rita",
    },
    {
      ...base,
      docId: "0192f3a4-5b6c-7d8e-9f00-112233445588",
      filename: "zurich-mandate.pdf",
      aclGroups: ["/acme/zurich"],
      docClass: "client",
      status: "REGISTERED",
      updatedAt: "2026-12-01T11:00:00Z",
      uploaderId: "bob",
    },
  ];
}

let store: DocumentGet[] = seedDocuments();
let nextDocId = 1;

export function resetMockState(): void {
  store = seedDocuments();
  nextDocId = 1;
}

export function getMockDocuments(): DocumentGet[] {
  return store.map((document) => ({ ...document }));
}

export function setMockDocuments(documents: DocumentGet[]): void {
  store = documents.map((document) => ({ ...document }));
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isDocClass(value: unknown): value is DocumentCreateRequest["docClass"] {
  return (
    typeof value === "string" &&
    (DOC_CLASSES as readonly string[]).includes(value)
  );
}

function isGroupList(value: unknown): value is string[] {
  return (
    Array.isArray(value) &&
    value.length > 0 &&
    value.every(
      (item) =>
        typeof item === "string" &&
        /^\/[A-Za-z0-9._-]+(\/[A-Za-z0-9._-]+)*$/.test(item),
    )
  );
}

export function isDocumentCreateRequest(
  value: unknown,
): value is DocumentCreateRequest {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.filename === "string" &&
    value.filename.length > 0 &&
    value.filename.length <= 255 &&
    typeof value.sizeBytes === "number" &&
    Number.isInteger(value.sizeBytes) &&
    value.sizeBytes >= 1 &&
    value.sizeBytes <= MAX_UPLOAD_BYTES &&
    typeof value.sha256 === "string" &&
    SHA256_PATTERN.test(value.sha256) &&
    value.mime === "application/pdf" &&
    isGroupList(value.aclGroups) &&
    isDocClass(value.docClass)
  );
}

export function isDocumentUpdateRequest(
  value: unknown,
): value is DocumentUpdateRequest {
  if (!isRecord(value)) {
    return false;
  }
  if (Object.keys(value).length === 0) {
    return false;
  }
  if (value.filename !== undefined) {
    if (
      typeof value.filename !== "string" ||
      value.filename.length === 0 ||
      value.filename.length > 255
    ) {
      return false;
    }
  }
  if (value.docClass !== undefined && !isDocClass(value.docClass)) {
    return false;
  }
  if (value.aclGroups !== undefined && !isGroupList(value.aclGroups)) {
    return false;
  }
  return true;
}

export function isDocumentArchiveRequest(
  value: unknown,
): value is DocumentArchiveRequest {
  if (!isRecord(value)) {
    return false;
  }
  return (
    value.reasonCode === undefined ||
    (typeof value.reasonCode === "string" &&
      /^[A-Z][A-Z0-9_]*$/.test(value.reasonCode) &&
      value.reasonCode.length <= 64)
  );
}

function decodeBase64Url(segment: string): string {
  const padded = segment
    .replace(/-/g, "+")
    .replace(/_/g, "/")
    .padEnd(Math.ceil(segment.length / 4) * 4, "=");
  return atob(padded);
}

/**
 * Dev/test only: read the claims from the bearer token so the in-memory mock can
 * apply the same tenant and ACL filter the backend will apply. The mock does not
 * verify the signature; the real API Gateway authorizer does.
 */
export function decodeClaims(authorization: string | null): MockClaims | null {
  if (!authorization?.startsWith("Bearer ")) {
    return null;
  }
  const segment = authorization.slice("Bearer ".length).split(".")[1];
  if (!segment) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(decodeBase64Url(segment));
    if (!isRecord(parsed)) {
      return null;
    }
    const sub = typeof parsed.sub === "string" ? parsed.sub : null;
    const tenant = typeof parsed.tenant === "string" ? parsed.tenant : null;
    if (!sub || !tenant) {
      return null;
    }
    return {
      sub,
      tenant,
      groups: toStringArray(parsed.groups),
      roles: toStringArray(parsed.roles),
    };
  } catch {
    return null;
  }
}

function canSee(claims: MockClaims, document: DocumentGet): boolean {
  return (
    document.tenant === claims.tenant &&
    document.aclGroups.some((group) => claims.groups.includes(group))
  );
}

function isAdmin(claims: MockClaims): boolean {
  return claims.roles.includes("records-admin");
}

export function listVisibleDocuments(
  claims: MockClaims,
  q: string | null,
  status: DocumentStatus | null,
): DocumentGet[] {
  const needle = q?.trim().toLowerCase() ?? "";
  return store
    .filter((document) => !document.archived && canSee(claims, document))
    .filter(
      (document) =>
        needle.length === 0 ||
        document.filename.toLowerCase().includes(needle),
    )
    .filter((document) => !status || document.status === status)
    .slice()
    .sort((left, right) => right.updatedAt.localeCompare(left.updatedAt));
}

export function createMockDocument(
  claims: MockClaims,
  body: DocumentCreateRequest,
): DocumentCreateResponse {
  const docId = `mock-doc-${nextDocId++}`;
  const document: DocumentGet = {
    docId,
    version: 1,
    filename: body.filename,
    sizeBytes: body.sizeBytes,
    sha256: body.sha256,
    mime: body.mime,
    aclGroups: [...body.aclGroups],
    docClass: body.docClass,
    tenant: claims.tenant,
    status: "UPLOADING",
    archived: false,
    reasonCode: null,
    currentStep: null,
    updatedAt: new Date().toISOString(),
    uploaderId: claims.sub,
  };
  store = [...store, document];
  return {
    docId,
    version: 1,
    uploadUrl: `${window.location.origin}/mock-uploads/${docId}`,
  };
}

function findVisible(
  claims: MockClaims,
  docId: string,
): DocumentGet | undefined {
  return store.find(
    (document) =>
      document.docId === docId && !document.archived && canSee(claims, document),
  );
}

export function getVisibleDocument(
  claims: MockClaims,
  docId: string,
): DocumentGet | null {
  return findVisible(claims, docId) ?? null;
}

export function updateMockDocument(
  claims: MockClaims,
  docId: string,
  body: DocumentUpdateRequest,
): DocumentGet | null {
  const current = findVisible(claims, docId);
  if (!current || !isAdmin(claims)) {
    return null;
  }
  const next: DocumentGet = {
    ...current,
    ...(body.filename !== undefined ? { filename: body.filename } : {}),
    ...(body.docClass !== undefined ? { docClass: body.docClass } : {}),
    ...(body.aclGroups !== undefined ? { aclGroups: [...body.aclGroups] } : {}),
    updatedAt: new Date().toISOString(),
  };
  store = store.map((document) =>
    document.docId === docId ? next : document,
  );
  return next;
}

export function archiveMockDocument(
  claims: MockClaims,
  docId: string,
  _body: DocumentArchiveRequest,
): DocumentGet | null {
  const current = findVisible(claims, docId);
  if (!current || !isAdmin(claims)) {
    return null;
  }
  const archived: DocumentGet = {
    ...current,
    archived: true,
    updatedAt: new Date().toISOString(),
  };
  store = store.map((document) =>
    document.docId === docId ? archived : document,
  );
  return archived;
}

export type MockUploadResult = "registered" | "not-found" | "mismatch";

/**
 * Dev/test only: emulate the registration worker's metadata check. S3 stores the
 * presigned ``x-amz-meta-sha256`` value on the object; registration fails closed
 * when it is missing or does not equal the declared hash.
 */
export function registerMockUpload(
  docId: string,
  sha256: string | null,
): MockUploadResult {
  const document = store.find(
    (item) => item.docId === docId && !item.archived,
  );
  if (!document) {
    return "not-found";
  }
  if (sha256 === null || sha256.trim().toLowerCase() !== document.sha256) {
    return "mismatch";
  }
  if (document.status === "UPLOADING") {
    store = store.map((item) =>
      item.docId === docId
        ? {
            ...item,
            status: "REGISTERED",
            updatedAt: new Date().toISOString(),
          }
        : item,
    );
  }
  return "registered";
}

const RETRY_STATUS: Record<ProcessingStep, DocumentStatus> = {
  REGISTER: "REGISTERED",
  EXTRACT: "EXTRACTING",
  REDACT: "REDACTING",
  PROMOTE: "REDACTING",
};

export function retryMockDocument(docId: string): RetryResponse | null {
  const current = store.find((document) => document.docId === docId);
  if (!current || current.status !== "QUARANTINED") {
    return null;
  }
  const status = current.currentStep
    ? RETRY_STATUS[current.currentStep]
    : "REGISTERED";
  const updatedAt = new Date().toISOString();
  const next: DocumentGet = {
    ...current,
    status,
    reasonCode: null,
    attempts: (current.attempts ?? 0) + 1,
    updatedAt,
  };
  store = store.map((document) =>
    document.docId === docId ? next : document,
  );
  return {
    docId: next.docId,
    version: next.version,
    status,
    currentStep: next.currentStep,
    attempts: next.attempts ?? 0,
    updatedAt,
  };
}
