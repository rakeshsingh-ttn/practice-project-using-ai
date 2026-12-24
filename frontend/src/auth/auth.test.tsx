import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosError, AxiosHeaders, type InternalAxiosRequestConfig } from "axios";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { apiClient } from "../api/client";
import { LoginPage } from "../pages/LoginPage";
import { useAuth } from "./AuthContext";
import { AuthProvider } from "./AuthProvider";
import { RequireAuth } from "./RequireAuth";
import { getToken, saveToken } from "./session";

const dave = { id: 4, name: "Dave", email: "dave@example.com", role: "requester" };

type Reply = [status: number, body: unknown];

const originalAdapter = apiClient.defaults.adapter;
let requests: { url: string; authorization: unknown }[];

/** Replaces only the network, so the real client and interceptors are tested. */
function serve(handler: (config: InternalAxiosRequestConfig) => Reply) {
  apiClient.defaults.adapter = async (config) => {
    requests.push({
      url: config.url ?? "",
      authorization: config.headers.get("Authorization"),
    });
    const [status, data] = handler(config);
    const response = {
      data,
      status,
      statusText: "",
      headers: new AxiosHeaders(),
      config,
    };
    if (status >= 400) {
      throw new AxiosError("failed", undefined, config, undefined, response);
    }
    return response;
  };
}

function PrivatePage() {
  const { user, logout } = useAuth();
  return (
    <>
      <p>Private page for {user?.name}</p>
      <button onClick={logout}>Log out</button>
      <button onClick={() => void apiClient.get("/tickets").catch(() => undefined)}>
        Load tickets
      </button>
    </>
  );
}

function renderApp(path = "/private") {
  const queryClient = new QueryClient();
  render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route element={<RequireAuth />}>
              <Route path="/private" element={<PrivatePage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return queryClient;
}

async function logIn(password: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), "dave@example.com");
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Log in" }));
}

const loginHeading = () => screen.findByRole("heading", { name: /log in/i });

beforeEach(() => {
  requests = [];
  sessionStorage.clear();
});

afterEach(() => {
  apiClient.defaults.adapter = originalAdapter;
});

describe("login flow", () => {
  it("test_logged_out_user_logs_in_and_returns_to_the_page_they_wanted", async () => {
    serve(() => [200, { access_token: "tok", token_type: "bearer", user: dave }]);
    renderApp("/private");

    expect(await loginHeading()).toBeInTheDocument();
    await logIn("right");

    expect(await screen.findByText("Private page for Dave")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Load tickets" }));
    expect(requests.at(-1)).toEqual({ url: "/tickets", authorization: "Bearer tok" });
  });

  it("test_wrong_password_shows_the_api_message", async () => {
    serve(() => [
      401,
      { detail: "Incorrect email or password", code: "INVALID_CREDENTIALS" },
    ]);
    renderApp("/login");
    await logIn("wrong");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Incorrect email or password",
    );
    expect(getToken()).toBeNull();
  });

  it("test_expired_session_returns_to_login_and_clears_cached_data", async () => {
    saveToken("tok");
    serve(({ url }) =>
      url === "/auth/me"
        ? [200, dave]
        : [401, { detail: "Expired", code: "NOT_AUTHENTICATED" }],
    );
    const queryClient = renderApp();
    await screen.findByText("Private page for Dave");
    queryClient.setQueryData(["tickets"], "Dave's private tickets");

    await userEvent.click(screen.getByRole("button", { name: "Load tickets" }));

    expect(await loginHeading()).toBeInTheDocument();
    expect(getToken()).toBeNull();
    expect(queryClient.getQueryData(["tickets"])).toBeUndefined();
  });

  it("test_logout_clears_the_token_and_cached_data", async () => {
    saveToken("tok");
    serve(() => [200, dave]);
    const queryClient = renderApp();
    await screen.findByText("Private page for Dave");
    queryClient.setQueryData(["tickets"], "Dave's private tickets");

    await userEvent.click(screen.getByRole("button", { name: "Log out" }));

    expect(await loginHeading()).toBeInTheDocument();
    expect(getToken()).toBeNull();
    expect(queryClient.getQueryData(["tickets"])).toBeUndefined();
  });

  it("test_reload_keeps_the_session_when_the_api_is_down", async () => {
    saveToken("tok");
    serve(() => [500, { detail: "An unexpected error occurred" }]);
    renderApp();

    expect(await screen.findByRole("alert")).toHaveTextContent("unexpected error");
    expect(getToken()).toBe("tok");
  });
});
