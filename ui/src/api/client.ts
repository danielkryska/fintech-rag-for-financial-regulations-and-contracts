import { API_BASE_URL } from "../config";

export { API_BASE_URL };

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  token?: string | null;
  signal?: AbortSignal;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

async function readErrorMessage(response: Response): Promise<string> {
  const text = await response.text().catch(() => "");
  if (text) {
    try {
      const parsed: unknown = JSON.parse(text);
      if (isRecord(parsed)) {
        const message = parsed.message ?? parsed.error;
        if (typeof message === "string" && message.length > 0) {
          return message;
        }
      }
    } catch {
      // The body was not JSON; fall through to the plain text.
    }
    return text.slice(0, 200);
  }
  return response.statusText || `Request failed with status ${response.status}`;
}

export async function requestAt<T>(
  baseUrl: string,
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  if (options.token) {
    headers.set("Authorization", `Bearer ${options.token}`);
  }
  const init: RequestInit = {
    method: options.method ?? "GET",
    headers,
    signal: options.signal,
  };
  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
    init.body = JSON.stringify(options.body);
  }

  const response = await fetch(`${baseUrl}${path}`, init);
  if (!response.ok) {
    throw new ApiError(response.status, await readErrorMessage(response));
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  return requestAt<T>(API_BASE_URL, path, options);
}

function readArrayBuffer(blob: Blob): Promise<ArrayBuffer> {
  if (typeof blob.arrayBuffer === "function") {
    return blob.arrayBuffer();
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => {
      if (reader.result instanceof ArrayBuffer) {
        resolve(reader.result);
      } else {
        reject(new Error("Could not read the selected file."));
      }
    });
    reader.addEventListener("error", () => {
      reject(reader.error ?? new Error("Could not read the selected file."));
    });
    reader.readAsArrayBuffer(blob);
  });
}

export async function sha256Hex(file: Blob): Promise<string> {
  // Copy into a local Uint8Array: a FileReader in a browser-embedded test
  // environment can hand back an ArrayBuffer from another realm, which
  // crypto.subtle rejects. The copy is at most 50 MB.
  const input = Uint8Array.from(new Uint8Array(await readArrayBuffer(file)));
  const digest = await crypto.subtle.digest("SHA-256", input);
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

export function uploadFile(
  url: string,
  file: Blob,
  sha256: string,
  onProgress: (percent: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("PUT", url);
    request.setRequestHeader("Content-Type", "application/pdf");
    // The presigned PUT is bound to the declared hash. Registration fails
    // closed when the object has no matching x-amz-meta-sha256 metadata.
    request.setRequestHeader("x-amz-meta-sha256", sha256);
    request.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && event.total > 0) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    });
    request.addEventListener("load", () => {
      if (request.status >= 200 && request.status < 300) {
        onProgress(100);
        resolve();
      } else {
        reject(new ApiError(request.status, "The file upload failed."));
      }
    });
    request.addEventListener("error", () => {
      reject(new Error("The file upload failed."));
    });
    request.addEventListener("abort", () => {
      reject(new Error("The file upload was cancelled."));
    });
    request.send(file);
  });
}
