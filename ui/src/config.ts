export const OIDC_ISSUER =
  import.meta.env.VITE_OIDC_ISSUER ?? "http://localhost:8080/realms/rag";

export const OIDC_CLIENT_ID = import.meta.env.VITE_OIDC_CLIENT_ID ?? "rag-web";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ??
  "http://localhost:4566/restapis/c50710dd/local/_user_request_"
).replace(/\/+$/, "");

// The edge stream is a separate service from the API Gateway BFF, so the
// relative `streamUrl` from POST /questions resolves against this origin.
export const EDGE_BASE_URL = (
  import.meta.env.VITE_EDGE_BASE_URL ?? "http://localhost:8081"
).replace(/\/+$/, "");
