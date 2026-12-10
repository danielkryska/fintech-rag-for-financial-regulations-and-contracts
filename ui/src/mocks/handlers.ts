import { HttpResponse, http } from "msw";
import type {
  DocumentArchiveRequest,
  DocumentList,
  DocumentStatus,
} from "../api/types";
import { API_BASE_URL } from "../config";
import { chatHandlers } from "./chat";
import {
  archiveMockDocument,
  createMockDocument,
  decodeClaims,
  getVisibleDocument,
  isDocumentArchiveRequest,
  isDocumentCreateRequest,
  isDocumentUpdateRequest,
  listVisibleDocuments,
  registerMockUpload,
  retryMockDocument,
  updateMockDocument,
  type MockClaims,
} from "./state";

const DOCUMENT_STATUSES = [
  "UPLOADING",
  "REGISTERED",
  "EXTRACTING",
  "REDACTING",
  "PROCESSED",
  "INDEXING",
  "INDEXED",
  "QUARANTINED",
] as const satisfies readonly DocumentStatus[];

function unauthorized(): Response {
  return HttpResponse.json({ message: "Unauthorized" }, { status: 401 });
}

function forbidden(): Response {
  return HttpResponse.json({ message: "Forbidden" }, { status: 403 });
}

function notFound(): Response {
  return HttpResponse.json({ message: "Document not found" }, { status: 404 });
}

function badRequest(message: string): Response {
  return HttpResponse.json({ message }, { status: 400 });
}

function authorize(request: Request): MockClaims | null {
  return decodeClaims(request.headers.get("authorization"));
}

function isAdmin(claims: MockClaims): boolean {
  return claims.roles.includes("records-admin");
}

function parseStatus(value: string | null): DocumentStatus | null | undefined {
  if (value === null || value === "") {
    return null;
  }
  const match = DOCUMENT_STATUSES.find((status) => status === value);
  return match;
}

export const handlers = [
  http.get(`${API_BASE_URL}/health`, () =>
    HttpResponse.json({ status: "ok" }),
  ),

  http.get(`${API_BASE_URL}/documents`, ({ request }) => {
    const claims = authorize(request);
    if (!claims) {
      return unauthorized();
    }
    const url = new URL(request.url);
    const status = parseStatus(url.searchParams.get("status"));
    if (status === undefined) {
      return badRequest("Unknown document status.");
    }
    const items = listVisibleDocuments(
      claims,
      url.searchParams.get("q"),
      status,
    );
    const body: DocumentList = { items, total: items.length };
    return HttpResponse.json(body);
  }),

  http.post(`${API_BASE_URL}/documents`, async ({ request }) => {
    const claims = authorize(request);
    if (!claims) {
      return unauthorized();
    }
    if (!isAdmin(claims)) {
      return forbidden();
    }
    const body: unknown = await request.json().catch(() => null);
    if (!isDocumentCreateRequest(body)) {
      return badRequest("Invalid document metadata.");
    }
    const foreignGroups = body.aclGroups.filter(
      (group) => !claims.groups.includes(group),
    );
    if (foreignGroups.length > 0) {
      return forbidden();
    }
    return HttpResponse.json(createMockDocument(claims, body), {
      status: 201,
    });
  }),

  http.get(`${API_BASE_URL}/documents/:docId`, ({ request, params }) => {
    const claims = authorize(request);
    if (!claims) {
      return unauthorized();
    }
    const document = getVisibleDocument(claims, String(params.docId));
    return document ? HttpResponse.json(document) : notFound();
  }),

  http.patch(`${API_BASE_URL}/documents/:docId`, async ({ request, params }) => {
    const claims = authorize(request);
    if (!claims) {
      return unauthorized();
    }
    const docId = String(params.docId);
    if (!getVisibleDocument(claims, docId)) {
      return notFound();
    }
    if (!isAdmin(claims)) {
      return forbidden();
    }
    const body: unknown = await request.json().catch(() => null);
    if (!isDocumentUpdateRequest(body)) {
      return badRequest("Invalid document update.");
    }
    const updated = updateMockDocument(claims, docId, body);
    return updated ? HttpResponse.json(updated) : notFound();
  }),

  http.delete(`${API_BASE_URL}/documents/:docId`, async ({ request, params }) => {
    const claims = authorize(request);
    if (!claims) {
      return unauthorized();
    }
    const docId = String(params.docId);
    if (!getVisibleDocument(claims, docId)) {
      return notFound();
    }
    if (!isAdmin(claims)) {
      return forbidden();
    }
    const body: unknown = await request.json().catch(() => ({}));
    if (!isDocumentArchiveRequest(body)) {
      return badRequest("Invalid archive request.");
    }
    const archived = archiveMockDocument(
      claims,
      docId,
      body as DocumentArchiveRequest,
    );
    return archived
      ? HttpResponse.json(archived, { status: 200 })
      : notFound();
  }),

  http.post(
    `${API_BASE_URL}/documents/:docId/retry`,
    ({ request, params }) => {
      const claims = authorize(request);
      if (!claims) {
        return unauthorized();
      }
      const docId = String(params.docId);
      if (!getVisibleDocument(claims, docId)) {
        return notFound();
      }
      if (!isAdmin(claims)) {
        return forbidden();
      }
      const result = retryMockDocument(docId);
      if (!result) {
        return HttpResponse.json(
          { message: "Document is not retryable." },
          { status: 409 },
        );
      }
      return HttpResponse.json(result);
    },
  ),

  // The presigned PUT target. Registration is emulated by checking the signed
  // x-amz-meta-sha256 against the declared hash, then flipping the record from
  // UPLOADING to REGISTERED, as the file-registration worker does. A missing or
  // mismatched header fails closed, matching S3 plus the real consumer.
  http.put(`${window.location.origin}/mock-uploads/:docId`, ({ request, params }) => {
    const result = registerMockUpload(
      String(params.docId),
      request.headers.get("x-amz-meta-sha256"),
    );
    if (result === "not-found") {
      return notFound();
    }
    if (result === "mismatch") {
      return forbidden();
    }
    return new HttpResponse(null, { status: 200 });
  }),

  ...chatHandlers,
];
