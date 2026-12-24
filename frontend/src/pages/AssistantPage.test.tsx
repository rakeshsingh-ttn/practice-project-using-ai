import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AxiosError, AxiosHeaders, type InternalAxiosRequestConfig } from "axios";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { apiClient } from "../api/client";
import type { AssistantAction, AssistantMessage, AssistantStatus } from "../types";
import { AssistantPage } from "./AssistantPage";

type Reply = [status: number, body: unknown];

const WORKING: AssistantStatus = {
  model: { ok: true, detail: "test-model" },
  knowledge_base: { ok: true, detail: "24 passages" },
  ticket_tools: { ok: true, detail: "5 tools" },
};

const originalAdapter = apiClient.defaults.adapter;
let sent: { url: string; body: unknown }[];
let loaded: string[];
let messages: AssistantMessage[];
let status: AssistantStatus;
let onPost: (url: string) => Reply | Promise<Reply>;

function message(id: number, values: Partial<AssistantMessage>): AssistantMessage {
  return {
    id,
    role: "assistant",
    text: "",
    created_at: "2026-01-01T00:00:00Z",
    sources: [],
    trace: [],
    action: null,
    ...values,
  };
}

function action(values: Partial<AssistantAction> = {}): AssistantAction {
  return {
    id: 5,
    tool: "create_ticket",
    status: "pending",
    confirm_label: "Create ticket",
    fields: [{ label: "Title", value: "Cannot log in" }],
    similar_tickets: [],
    ...values,
  };
}

/** Replaces only the network, so the real client, hooks and page are tested. */
async function serve(config: InternalAxiosRequestConfig) {
  const url = config.url ?? "";
  let reply: Reply = [404, { detail: "Not found", code: "NOT_FOUND" }];
  if (config.method === "get") {
    loaded.push(url);
  }
  if (config.method === "post") {
    sent.push({ url, body: JSON.parse(String(config.data)) });
    reply = await onPost(url);
  } else if (url === "/assistant/status") {
    reply = [200, status];
  } else if (url === "/assistant/conversations") {
    reply = [200, [{ id: 1, title: "Login problem", updated_at: "2026-01-01" }]];
  } else if (url === "/assistant/conversations/1") {
    reply = [200, { id: 1, title: "Login problem", updated_at: "", messages }];
  }
  const [code, data] = reply;
  const response = {
    data,
    status: code,
    statusText: "",
    headers: new AxiosHeaders(),
    config,
  };
  if (code >= 400) {
    throw new AxiosError("failed", undefined, config, undefined, response);
  }
  return response;
}

function renderPage(path = "/assistant/1") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Link to="/tickets">Tickets</Link>
        <Routes>
          <Route path="assistant/:id?" element={<AssistantPage />} />
          <Route path="tickets" element={<p>All tickets</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const input = () => screen.getByRole("textbox", { name: "Your message" });

beforeEach(() => {
  sent = [];
  loaded = [];
  messages = [];
  status = WORKING;
  onPost = () => [500, { detail: "Not prepared" }];
  apiClient.defaults.adapter = serve;
});

afterEach(() => {
  apiClient.defaults.adapter = originalAdapter;
});

describe("AssistantPage", () => {
  it("test_first_message_starts_a_conversation_and_shows_the_answer", async () => {
    let finish = () => {};
    onPost = () =>
      new Promise((resolve) => {
        finish = () => {
          messages = [
            message(1, { role: "user", text: "Hello there" }),
            message(2, { text: "How can I help?" }),
          ];
          resolve([201, { conversation_id: 1, message: messages[1] }]);
        };
      });
    renderPage("/assistant");

    await userEvent.type(input(), "Hello there{Enter}");

    expect(await screen.findByText("Working on it…")).toBeInTheDocument();
    expect(
      screen.getByLabelText("Your message", { selector: "article" }),
    ).toBeVisible();
    finish();
    expect(await screen.findByText("How can I help?")).toBeInTheDocument();
    expect(screen.getAllByText("Hello there")).toHaveLength(1);
    expect(screen.queryByText("Working on it…")).not.toBeInTheDocument();
    expect(sent).toEqual([
      { url: "/assistant/messages", body: { text: "Hello there" } },
    ]);
  });

  it("test_text_typed_while_the_first_answer_loads_is_kept", async () => {
    let finish = () => {};
    onPost = () =>
      new Promise((resolve) => {
        finish = () => {
          messages = [message(1, { text: "What happens exactly?" })];
          resolve([201, { conversation_id: 1, message: messages[0] }]);
        };
      });
    renderPage("/assistant");
    await userEvent.type(input(), "I want to report a problem{Enter}");
    await userEvent.type(input(), "The login fails");

    finish();

    expect(await screen.findByText("What happens exactly?")).toBeInTheDocument();
    expect(input()).toHaveValue("The login fails");

    await userEvent.click(screen.getByRole("link", { name: /Login problem/ }));
    expect(input()).toHaveValue("The login fails");

    await userEvent.click(screen.getByRole("link", { name: "New conversation" }));
    expect(input()).toHaveValue("");
    expect(screen.queryByText("What happens exactly?")).toBeNull();
  });

  it("test_answer_does_not_pull_the_user_back_from_another_page", async () => {
    let finish = () => {};
    onPost = () =>
      new Promise((resolve) => {
        finish = () =>
          resolve([201, { conversation_id: 1, message: message(1, { text: "Hi" }) }]);
      });
    renderPage("/assistant");
    await userEvent.type(input(), "Hello there{Enter}");
    await userEvent.click(screen.getByRole("link", { name: "Tickets" }));

    finish();

    await waitFor(() => expect(loaded).toContain("/assistant/conversations/1"));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.getByText("All tickets")).toBeInTheDocument();
  });

  it("test_next_message_continues_the_conversation", async () => {
    messages = [message(1, { text: "How can I help?" })];
    onPost = () => [201, { conversation_id: 1, message: messages[0] }];
    renderPage();
    await screen.findByText("How can I help?");

    await userEvent.type(input(), "Line one{Shift>}{Enter}{/Shift}line two{Enter}");

    await screen.findByText("How can I help?");
    expect(sent[0]?.body).toEqual({ text: "Line one\nline two", conversation_id: 1 });
  });

  it("test_text_is_kept_when_sending_fails", async () => {
    onPost = () => [500, { detail: "An unexpected error occurred" }];
    renderPage();

    await userEvent.type(input(), "Please help{Enter}");

    expect(await screen.findByRole("alert")).toHaveTextContent("unexpected error");
    expect(input()).toHaveValue("Please help");
  });

  it("test_proposed_change_is_shown_and_sent_only_after_the_click", async () => {
    messages = [message(1, { text: "Shall I create it?", action: action() })];
    onPost = () => {
      messages = [
        message(1, {
          text: "Shall I create it?",
          action: action({ status: "done" }),
        }),
        message(2, { text: "I created ticket #1007." }),
      ];
      return [200, { conversation_id: 1, message: messages[1] }];
    };
    renderPage();
    const card = await screen.findByRole("group", { name: "Proposed change" });
    expect(within(card).getByText("Cannot log in")).toBeInTheDocument();
    expect(sent).toEqual([]);

    await userEvent.click(within(card).getByRole("button", { name: "Create ticket" }));

    expect(await screen.findByRole("link", { name: "#1007" })).toHaveAttribute(
      "href",
      "/tickets/1007",
    );
    expect(sent).toEqual([
      { url: "/assistant/actions/5/decision", body: { decision: "confirm" } },
    ]);
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create ticket" })).toBeNull();
    expect(screen.getByRole("log")).toHaveFocus();
  });

  it("test_failed_decision_shows_what_really_happened", async () => {
    messages = [message(1, { text: "Shall I create it?", action: action() })];
    onPost = () => {
      // It was confirmed in another tab.
      messages = [
        message(1, {
          text: "Shall I create it?",
          action: action({ status: "done" }),
        }),
        message(2, { text: "I created ticket #1007." }),
      ];
      return [409, { detail: "This request was already answered" }];
    };
    renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Create ticket" }));

    expect(await screen.findByText("Done")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create ticket" })).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("already answered");
  });

  it("test_change_that_is_offered_again_has_one_card", async () => {
    messages = [
      message(1, { text: "Shall I create it?", action: action() }),
      message(2, { text: "Not reachable, try again.", action: action() }),
    ];
    renderPage();

    const [question, retry] = await screen.findAllByRole("article");
    expect(within(question!).queryByRole("group")).toBeNull();
    expect(within(retry!).getByRole("button", { name: "Create ticket" })).toBeVisible();
  });

  it("test_card_without_content_is_hidden", async () => {
    messages = [
      message(1, { text: "Shall I close it?", action: action({ fields: [] }) }),
      message(2, { role: "user", text: "Something else" }),
    ];
    renderPage();

    expect(await screen.findByText("Shall I close it?")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Proposed change" })).toBeNull();
  });

  it("test_similar_ticket_can_get_the_text_instead", async () => {
    const similar = [{ id: 1001, title: "Login fails", status: "Open" }];
    messages = [
      message(1, {
        text: "Is it the same problem?",
        action: action({ similar_tickets: similar, confirm_label: "Create new" }),
      }),
    ];
    onPost = () => [200, { conversation_id: 1, message: messages[0] }];
    renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Add to #1001" }));

    expect(sent[0]?.body).toEqual({ decision: "add_to_existing", ticket_id: 1001 });
  });

  it("test_older_proposals_cannot_be_confirmed", async () => {
    messages = [
      message(1, { text: "Shall I create it?", action: action() }),
      message(2, { role: "user", text: "Something else" }),
    ];
    renderPage();

    expect(await screen.findByText("Cannot log in")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create ticket" })).toBeNull();
  });

  it("test_answer_is_shown_as_plain_text_with_sources_and_steps", async () => {
    const text = '<img src="x"> [click](https://evil.example) as in [1], see #123';
    messages = [
      message(1, {
        text,
        sources: [
          { number: 1, document: "sla.md", heading: "Targets", text: "P1: 30 minutes" },
        ],
        trace: [{ kind: "knowledge", text: "Searched for “sla”" }],
      }),
    ];
    renderPage();

    const answer = await screen.findByRole("article");
    expect(answer).toHaveTextContent(text);
    expect(answer.querySelector("img")).toBeNull();
    // The only link is the ticket number, and it stays inside the app.
    expect(within(answer).getAllByRole("link")).toHaveLength(1);
    expect(within(answer).getByRole("link")).toHaveAttribute("href", "/tickets/123");
    expect(
      within(answer).getByText("Source [1]: Targets (sla.md)"),
    ).toBeInTheDocument();
    expect(within(answer).getByText("P1: 30 minutes")).toBeInTheDocument();
    expect(within(answer).getByText(/Searched for/)).toBeInTheDocument();
  });

  it("test_missing_parts_are_named", async () => {
    status = {
      ...WORKING,
      model: { ok: false, detail: "GEMINI_API_KEY is not set" },
      ticket_tools: { ok: false, detail: "Connection refused" },
    };
    renderPage();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("GEMINI_API_KEY is not set");
    expect(alert).toHaveTextContent("tickets cannot be read or changed");
    expect(alert).not.toHaveTextContent("documents cannot be searched");
  });

  it("test_unknown_conversation_shows_the_error", async () => {
    renderPage("/assistant/99");

    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });
});
