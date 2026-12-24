import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import * as authApi from "../api/auth";
import { onUnauthorized } from "../api/client";
import { getErrorMessage, toApiError } from "../api/errors";
import type { User } from "../types";
import { AuthContext, type AuthState } from "./AuthContext";
import { clearToken, getToken, saveToken } from "./session";

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [isRestoring, setIsRestoring] = useState(() => getToken() !== null);
  const [restoreError, setRestoreError] = useState<string | null>(null);

  const logout = useCallback(() => {
    clearToken();
    setUser(null);
    // The next user of this tab must not see cached data from the last one.
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => onUnauthorized(logout), [logout]);

  useEffect(() => {
    if (getToken() === null) {
      return;
    }
    let isCurrent = true;
    authApi
      .getMe()
      .then((me) => {
        if (isCurrent) {
          setUser(me);
        }
      })
      .catch((error: unknown) => {
        // A rejected token (401) was already cleared by onUnauthorized.
        if (isCurrent && toApiError(error).status !== 401) {
          setRestoreError(getErrorMessage(error));
        }
      })
      .finally(() => {
        if (isCurrent) {
          setIsRestoring(false);
        }
      });
    return () => {
      isCurrent = false;
    };
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      const result = await authApi.login({ email, password });
      queryClient.clear();
      saveToken(result.access_token);
      setRestoreError(null);
      setUser(result.user);
    },
    [queryClient],
  );

  const value = useMemo<AuthState>(
    () => ({ user, isRestoring, restoreError, login, logout }),
    [user, isRestoring, restoreError, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
