/**
 * Where the login token is kept.
 *
 * sessionStorage belongs to one browser tab and is cleared when it closes. The
 * token lives for less time than in localStorage, and a customer and a support
 * agent can be logged in side by side in two tabs.
 */
const TOKEN_KEY = "support-tickets.token";

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function saveToken(token: string): void {
  sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  sessionStorage.removeItem(TOKEN_KEY);
}
