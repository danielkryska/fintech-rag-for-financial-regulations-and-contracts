import {
  InMemoryWebStorage,
  UserManager,
  WebStorageStateStore,
} from "oidc-client-ts";
import { OIDC_CLIENT_ID, OIDC_ISSUER } from "../config";

const origin = window.location.origin;

export const userManager = new UserManager({
  authority: OIDC_ISSUER,
  client_id: OIDC_CLIENT_ID,
  redirect_uri: `${origin}/auth/popup-callback`,
  popup_redirect_uri: `${origin}/auth/popup-callback`,
  silent_redirect_uri: `${origin}/auth/silent-callback`,
  post_logout_redirect_uri: `${origin}/`,
  response_type: "code",
  scope: "openid",
  automaticSilentRenew: true,
  monitorSession: false,
  loadUserInfo: false,
  userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
  stateStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
});
