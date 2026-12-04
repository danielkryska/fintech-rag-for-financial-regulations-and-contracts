import { useEffect, useState } from "react";
import type {
  DocumentArchiveRequest,
  DocumentGet,
  DocumentList,
  DocumentUpdateRequest,
  RetryResponse,
} from "../api/types";
import { ApiError, apiRequest } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { isRecordsAdmin } from "../auth/claims";
import { Dialog } from "../components/Dialog";
import { StatusBadge } from "../components/StatusBadge";
import {
  describeReason,
  isFinalStatus,
  sortDocuments,
  statusMeaning,
  stepLabel,
} from "../files/processing";

const SEARCH_DEBOUNCE_MS = 250;
const POLL_INTERVAL_MS = 10_000;

function describeError(cause: unknown): string {
  if (cause instanceof ApiError) {
    return cause.message;
  }
  if (cause instanceof Error) {
    return cause.message;
  }
  return "Unexpected error";
}

function formatUpdatedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export function FilesPage() {
  const { user, getAccessToken } = useAuth();
  const token = getAccessToken();
  const admin = isRecordsAdmin(user);

  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [documents, setDocuments] = useState<DocumentGet[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const [renaming, setRenaming] = useState<DocumentGet | null>(null);
  const [renameName, setRenameName] = useState("");
  const [renameError, setRenameError] = useState<string | null>(null);
  const [archiving, setArchiving] = useState<DocumentGet | null>(null);
  const [archiveError, setArchiveError] = useState<string | null>(null);
  const [retryingDocId, setRetryingDocId] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);
  const [isMutating, setIsMutating] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(
      () => setDebouncedQuery(query.trim()),
      SEARCH_DEBOUNCE_MS,
    );
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    const controller = new AbortController();
    setIsLoading(true);
    setError(null);

    const params = new URLSearchParams();
    if (debouncedQuery) {
      params.set("q", debouncedQuery);
    }
    const suffix = params.toString() ? `?${params.toString()}` : "";

    apiRequest<DocumentList>(`/documents${suffix}`, {
      token,
      signal: controller.signal,
    })
      .then((list) => {
        if (!controller.signal.aborted) {
          setDocuments(sortDocuments(list.items));
        }
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        if (cause instanceof DOMException && cause.name === "AbortError") {
          return;
        }
        setError(describeError(cause));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsLoading(false);
        }
      });

    return () => controller.abort();
  }, [debouncedQuery, refreshKey, token]);

  const hasNonFinal = documents.some(
    (document) => !isFinalStatus(document.status),
  );

  useEffect(() => {
    if (!hasNonFinal) {
      return;
    }
    const controller = new AbortController();
    const params = new URLSearchParams();
    if (debouncedQuery) {
      params.set("q", debouncedQuery);
    }
    const suffix = params.toString() ? `?${params.toString()}` : "";

    const interval = window.setInterval(() => {
      apiRequest<DocumentList>(`/documents${suffix}`, {
        token,
        signal: controller.signal,
      })
        .then((list) => {
          if (!controller.signal.aborted) {
            setDocuments(sortDocuments(list.items));
            setError(null);
          }
        })
        .catch((cause: unknown) => {
          if (controller.signal.aborted) {
            return;
          }
          if (cause instanceof DOMException && cause.name === "AbortError") {
            return;
          }
          setError(describeError(cause));
        });
    }, POLL_INTERVAL_MS);

    return () => {
      window.clearInterval(interval);
      controller.abort();
    };
  }, [hasNonFinal, debouncedQuery, token]);

  const openRename = (document: DocumentGet) => {
    setRenaming(document);
    setRenameName(document.filename);
    setRenameError(null);
  };

  const submitRename = async () => {
    if (!renaming) {
      return;
    }
    const filename = renameName.trim();
    if (!filename) {
      setRenameError("Enter a file name.");
      return;
    }
    setIsMutating(true);
    setRenameError(null);
    try {
      const body: DocumentUpdateRequest = { filename };
      await apiRequest<unknown>(
        `/documents/${encodeURIComponent(renaming.docId)}`,
        { method: "PATCH", body, token },
      );
      setRenaming(null);
      setRefreshKey((key) => key + 1);
    } catch (cause: unknown) {
      setRenameError(describeError(cause));
    } finally {
      setIsMutating(false);
    }
  };

  const submitArchive = async () => {
    if (!archiving) {
      return;
    }
    setIsMutating(true);
    setArchiveError(null);
    try {
      const body: DocumentArchiveRequest = {};
      await apiRequest<unknown>(
        `/documents/${encodeURIComponent(archiving.docId)}`,
        { method: "DELETE", body, token },
      );
      setArchiving(null);
      setRefreshKey((key) => key + 1);
    } catch (cause: unknown) {
      setArchiveError(describeError(cause));
    } finally {
      setIsMutating(false);
    }
  };

  const submitRetry = async (document: DocumentGet) => {
    setRetryingDocId(document.docId);
    setRetryError(null);
    try {
      await apiRequest<RetryResponse>(
        `/documents/${encodeURIComponent(document.docId)}/retry`,
        { method: "POST", token },
      );
      setRefreshKey((key) => key + 1);
    } catch (cause: unknown) {
      setRetryError(describeError(cause));
    } finally {
      setRetryingDocId(null);
    }
  };

  return (
    <section className="panel" aria-labelledby="files-title">
      <header className="page-header">
        <div>
          <h1 id="files-title">Files</h1>
          <p className="page-subtitle">
            Files you are entitled to see in {user?.tenant || "your tenant"}.
          </p>
        </div>
        <button
          type="button"
          className="secondary"
          onClick={() => setRefreshKey((key) => key + 1)}
          disabled={isLoading}
        >
          Refresh
        </button>
      </header>

      <form
        className="search"
        role="search"
        onSubmit={(event) => event.preventDefault()}
      >
        <label htmlFor="file-search">Search files</label>
        <input
          id="file-search"
          type="search"
          placeholder="Search by file name"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </form>

      {retryError ? (
        <div className="state state--error" role="alert">
          Could not retry the file: {retryError}
        </div>
      ) : null}

      {error ? (
        <div className="state state--error" role="alert">
          <p>Could not load files: {error}</p>
          <button
            type="button"
            className="secondary"
            onClick={() => setRefreshKey((key) => key + 1)}
          >
            Retry
          </button>
        </div>
      ) : isLoading ? (
        <p className="state" role="status">
          Loading files...
        </p>
      ) : documents.length === 0 ? (
        <p className="state">
          {debouncedQuery
            ? "No files match your search."
            : "No files yet. Upload a PDF to get started."}
        </p>
      ) : (
        <div className="table-wrap">
          <table aria-label="Files">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Status</th>
                <th scope="col">Step</th>
                <th scope="col">Issue</th>
                <th scope="col">Doc class</th>
                <th scope="col">ACL group</th>
                <th scope="col">Updated</th>
                {admin ? (
                  <th scope="col" className="actions-column">
                    Actions
                  </th>
                ) : null}
              </tr>
            </thead>
            <tbody>
              {documents.map((document) => {
                const meaning = statusMeaning(document.status);
                const reason = describeReason(document.reasonCode);
                return (
                  <tr key={document.docId}>
                    <td className="file-name">{document.filename}</td>
                    <td>
                      <StatusBadge status={document.status} />
                      {meaning ? (
                        <span className="status-meaning">{meaning}</span>
                      ) : null}
                    </td>
                    <td className="processing-step">
                      {stepLabel(document.currentStep)}
                    </td>
                    <td className="issue-reason">{reason ?? "—"}</td>
                    <td>{document.docClass}</td>
                    <td>{document.aclGroups.join(", ")}</td>
                    <td>{formatUpdatedAt(document.updatedAt)}</td>
                    {admin ? (
                      <td className="actions-column">
                        {document.status === "QUARANTINED" ? (
                          <button
                            type="button"
                            className="link-button"
                            aria-label={`Retry ${document.filename}`}
                            onClick={() => void submitRetry(document)}
                            disabled={retryingDocId !== null}
                          >
                            {retryingDocId === document.docId
                              ? "Retrying..."
                              : "Retry"}
                          </button>
                        ) : null}
                        <button
                          type="button"
                          className="link-button"
                          aria-label={`Rename ${document.filename}`}
                          onClick={() => openRename(document)}
                        >
                          Rename
                        </button>
                        <button
                          type="button"
                          className="link-button danger"
                          aria-label={`Archive ${document.filename}`}
                          onClick={() => {
                            setArchiving(document);
                            setArchiveError(null);
                          }}
                        >
                          Archive
                        </button>
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {renaming ? (
        <Dialog
          title={`Rename ${renaming.filename}`}
          onClose={() => {
            if (!isMutating) {
              setRenaming(null);
            }
          }}
        >
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submitRename();
            }}
          >
            <label htmlFor="rename-input">New file name</label>
            <input
              id="rename-input"
              value={renameName}
              onChange={(event) => setRenameName(event.target.value)}
              autoFocus
            />
            {renameError ? (
              <p className="form-error" role="alert">
                {renameError}
              </p>
            ) : null}
            <div className="dialog-actions">
              <button
                type="button"
                className="secondary"
                onClick={() => setRenaming(null)}
                disabled={isMutating}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="primary"
                disabled={isMutating || renameName.trim().length === 0}
              >
                Save
              </button>
            </div>
          </form>
        </Dialog>
      ) : null}

      {archiving ? (
        <Dialog
          title={`Archive ${archiving.filename}`}
          onClose={() => {
            if (!isMutating) {
              setArchiving(null);
            }
          }}
        >
          <p>
            Archived files are retained for compliance and removed from the
            active list. This does not delete the file.
          </p>
          {archiveError ? (
            <p className="form-error" role="alert">
              {archiveError}
            </p>
          ) : null}
          <div className="dialog-actions">
            <button
              type="button"
              className="secondary"
              onClick={() => setArchiving(null)}
              disabled={isMutating}
            >
              Cancel
            </button>
            <button
              type="button"
              className="primary danger"
              onClick={() => void submitArchive()}
              disabled={isMutating}
            >
              Archive
            </button>
          </div>
        </Dialog>
      ) : null}
    </section>
  );
}
