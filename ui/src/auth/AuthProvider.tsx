import type { User, UserManager } from "oidc-client-ts";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { toAppUser } from "./claims";
import { AuthContext, type AuthState } from "./AuthContext";
import { userManager as defaultUserManager } from "./userManager";

interface AuthProviderProps {
  children: ReactNode;
  manager?: UserManager;
}

function isPopupCancelled(error: unknown): boolean {
  return (
    error instanceof Error &&
    /popup|closed|cancel|abort/i.test(`${error.name} ${error.message}`)
  );
}

export function AuthProvider({
  children,
  manager = defaultUserManager,
}: AuthProviderProps) {
  const [user, setUser] = useState<AuthState["user"]>(null);
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);

  const applyUser = useCallback((next: User | null) => {
    if (!next || next.expired) {
      setUser(null);
      setAccessToken(null);
      return;
    }
    setUser(toAppUser(next.profile));
    setAccessToken(next.access_token);
  }, []);

  useEffect(() => {
    mounted.current = true;

    const onUserLoaded = (next: User) => applyUser(next);
    const onUserUnloaded = () => applyUser(null);

    manager.events.addUserLoaded(onUserLoaded);
    manager.events.addUserUnloaded(onUserUnloaded);
    manager.events.addUserSignedOut(onUserUnloaded);

    manager
      .getUser()
      .then((existing) => {
        if (!mounted.current) {
          return;
        }
        if (existing && !existing.expired) {
          applyUser(existing);
          manager.startSilentRenew();
        }
      })
      .catch(() => {
        if (mounted.current) {
          applyUser(null);
        }
      })
      .finally(() => {
        if (mounted.current) {
          setIsLoading(false);
        }
      });

    return () => {
      mounted.current = false;
      manager.events.removeUserLoaded(onUserLoaded);
      manager.events.removeUserUnloaded(onUserUnloaded);
      manager.events.removeUserSignedOut(onUserUnloaded);
      manager.stopSilentRenew();
    };
  }, [manager, applyUser]);

  const signIn = useCallback(() => {
    setError(null);
    void manager
      .signinPopup()
      .then((next) => {
        if (mounted.current) {
          applyUser(next);
          manager.startSilentRenew();
        }
      })
      .catch((cause: unknown) => {
        if (!isPopupCancelled(cause) && mounted.current) {
          setError("Sign-in failed. Please try again.");
        }
      });
  }, [manager, applyUser]);

  const signOut = useCallback(() => {
    applyUser(null);
    void manager.signoutRedirect().catch(() => {
      // The browser is already leaving; the in-memory user is cleared either way.
    });
  }, [manager, applyUser]);

  const value = useMemo<AuthState>(
    () => ({
      user,
      isLoading,
      error,
      signIn,
      signOut,
      getAccessToken: () => accessToken,
    }),
    [user, isLoading, error, signIn, signOut, accessToken],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
