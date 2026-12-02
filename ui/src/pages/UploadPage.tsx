import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type {
  DocumentCreateRequest,
  DocumentCreateResponse,
} from "../api/types";
import { ApiError, apiRequest, sha256Hex, uploadFile } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { validatePdf } from "../upload/rules";

const DOC_CLASSES = [
  { value: "general", label: "General" },
  { value: "regulated", label: "Regulated" },
  { value: "client", label: "Client" },
] as const;

function describeError(cause: unknown): string {
  if (cause instanceof ApiError || cause instanceof Error) {
    return cause.message;
  }
  return "Upload failed. Please try again.";
}

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }
  if (bytes >= 1024) {
    return `${Math.round(bytes / 1024)} KB`;
  }
  return `${bytes} B`;
}

export function UploadPage() {
  const { user, getAccessToken } = useAuth();
  const navigate = useNavigate();

  const [file, setFile] = useState<File | null>(null);
  const [aclGroups, setAclGroups] = useState<string[]>(() =>
    user && user.groups[0] ? [user.groups[0]] : [],
  );
  const [docClass, setDocClass] =
    useState<DocumentCreateRequest["docClass"]>("general");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [progress, setProgress] = useState(0);

  const groups = user?.groups ?? [];

  const toggleGroup = (group: string) => {
    setAclGroups((current) =>
      current.includes(group)
        ? current.filter((item) => item !== group)
        : [...current, group],
    );
  };

  const submit = async () => {
    setValidationError(null);
    setUploadError(null);

    if (!file) {
      setValidationError("Choose a PDF file to upload.");
      return;
    }
    const invalid = validatePdf(file);
    if (invalid) {
      setValidationError(invalid);
      return;
    }
    if (aclGroups.length === 0) {
      setValidationError("Select at least one ACL group from your token.");
      return;
    }
    const token = getAccessToken();
    if (!token) {
      setUploadError("You are not signed in.");
      return;
    }

    setIsUploading(true);
    setProgress(0);
    try {
      const sha256 = await sha256Hex(file);
      const body: DocumentCreateRequest = {
        filename: file.name,
        sizeBytes: file.size,
        sha256,
        mime: "application/pdf",
        aclGroups,
        docClass,
      };
      const created = await apiRequest<DocumentCreateResponse>("/documents", {
        method: "POST",
        body,
        token,
      });
      await uploadFile(created.uploadUrl, file, sha256, setProgress);
      navigate("/files");
    } catch (cause: unknown) {
      setUploadError(describeError(cause));
    } finally {
      setIsUploading(false);
    }
  };

  return (
    <section className="panel" aria-labelledby="upload-title">
      <header className="page-header">
        <div>
          <h1 id="upload-title">Upload files</h1>
          <p className="page-subtitle">
            PDF only, up to 50 MB. The file is visible to the ACL groups you
            select.
          </p>
        </div>
      </header>

      {groups.length === 0 ? (
        <p className="form-error" role="alert">
          Your token has no ACL groups, so you cannot upload a file.
        </p>
      ) : null}

      <form
        className="upload-form"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <label htmlFor="pdf-file">PDF file</label>
        <input
          id="pdf-file"
          type="file"
          accept="application/pdf,.pdf"
          disabled={isUploading}
          onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setValidationError(null);
            setUploadError(null);
            setProgress(0);
          }}
        />
        {file ? (
          <p className="file-summary">
            {file.name} ({formatSize(file.size)})
          </p>
        ) : null}

        <fieldset className="fieldset" disabled={isUploading || groups.length === 0}>
          <legend>ACL group</legend>
          <p className="hint">Only these groups can see the file.</p>
          {groups.map((group) => (
            <label key={group} className="checkbox-row">
              <input
                type="checkbox"
                checked={aclGroups.includes(group)}
                onChange={() => toggleGroup(group)}
              />
              <span>{group}</span>
            </label>
          ))}
        </fieldset>

        <label htmlFor="doc-class">Document class</label>
        <select
          id="doc-class"
          value={docClass}
          disabled={isUploading}
          onChange={(event) =>
            setDocClass(event.target.value as DocumentCreateRequest["docClass"])
          }
        >
          {DOC_CLASSES.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>

        {validationError ? (
          <p className="form-error" role="alert">
            {validationError}
          </p>
        ) : null}
        {uploadError ? (
          <p className="form-error" role="alert">
            {uploadError}
          </p>
        ) : null}

        {isUploading ? (
          <div className="progress">
            <progress
              aria-label="Upload progress"
              max={100}
              value={progress}
            />
            <span>{progress}%</span>
          </div>
        ) : null}

        <div className="form-actions">
          <button
            type="submit"
            className="primary"
            disabled={isUploading || groups.length === 0}
          >
            {isUploading ? "Uploading..." : "Upload"}
          </button>
        </div>
      </form>
    </section>
  );
}
