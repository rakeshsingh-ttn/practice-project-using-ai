import { createContext, useContext } from "react";

import type { User } from "../types";

export interface AuthState {
  /** The logged-in user, or null when nobody is logged in. */
  user: User | null;
  /** True while a saved token is being checked after a page reload. */
  isRestoring: boolean;
  /** Set when a saved token could not be checked, e.g. the API is down. */
  restoreError: string | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

export const AuthContext = createContext<AuthState | null>(null);

export function useAuth(): AuthState {
  const value = useContext(AuthContext);
  if (!value) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return value;
}
