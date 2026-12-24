import axios from "axios";

import { clearToken, getToken } from "../auth/session";
import { toApiError } from "./errors";

const baseURL = import.meta.env.VITE_API_URL ?? "http://localhost:8000/api/v1";

let unauthorizedListener: (() => void) | null = null;

/** Register what happens when the API rejects the login token. */
export function onUnauthorized(listener: () => void): () => void {
  unauthorizedListener = listener;
  return () => {
    unauthorizedListener = null;
  };
}

export const apiClient = axios.create({
  baseURL,
  headers: {
    "Content-Type": "application/json",
  },
});

apiClient.interceptors.request.use((config) => {
  const token = getToken();
  if (token) {
    config.headers.set("Authorization", `Bearer ${token}`);
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  async (error: unknown) => {
    // Blob responses (e.g. CSV export) may still return JSON error bodies.
    if (axios.isAxiosError(error) && error.response?.data instanceof Blob) {
      try {
        const text = await error.response.data.text();
        const body = JSON.parse(text) as {
          detail?: string;
          code?: string;
          field?: string;
        };
        if (typeof body.detail === "string") {
          error.response.data = body;
        }
      } catch {
        // Keep original blob/error if parsing fails.
      }
    }

    const apiError = toApiError(error);
    // A wrong password is also a 401, but it does not end an existing session.
    if (apiError.status === 401 && apiError.code !== "INVALID_CREDENTIALS") {
      clearToken();
      unauthorizedListener?.();
    }
    if (import.meta.env.DEV) {
      console.error("[api]", apiError.message, {
        status: apiError.status,
        code: apiError.code,
        field: apiError.field,
      });
    }
    return Promise.reject(apiError);
  },
);
