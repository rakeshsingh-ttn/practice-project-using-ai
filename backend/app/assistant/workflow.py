"""How the assistant handles one message, as a LangGraph graph.

    START ── "yes" ─► carry_out ─► END
          ── "no" ──► drop ──────► END
          ── else ──► find_tools ─► ask_model ─► check_answer ─► END
                                     ▲     │          │
                                     ├─────┼──────────┘ one correction
                                     │     ├─► search_knowledge ┐ RAG
                                     ├─────┼─► read_tickets     ┤ MCP, read only
                                     │     └─► prepare_change   ┘ MCP, needs a yes
                                     └─ results        └─► END with a question

The model decides which tools to use and in which order. The code decides what a tool
call may do: reading happens at once, and a change only becomes a question to the user.
"""

from __future__ import annotations

import logging
import operator
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.assistant.actions import (
    CHANGE_TOOLS,
    DETAILS_MISSING,
    READ_TOOLS,
    Action,
    ActionResult,
    Decision,
    NotPossibleError,
    carry_out,
    prepare,
    question,
)
from app.assistant.answer_check import (
    Facts,
    Problem,
    find_problem,
    numbered_sources,
    ticket_numbers,
)
from app.assistant.knowledge import KnowledgeBase, KnowledgeBaseError, SearchResult
from app.assistant.llm import (
    LanguageModel,
    LanguageModelError,
    Step,
    ToolCall,
    ToolDefinition,
    tool_returned,
    user_said,
)
from app.assistant.prompts import NO_TICKET_TOOLS, NOTHING_FOUND, PASSAGES_FOUND
from app.assistant.ticket_tools import TicketTools, TicketToolsError

logger = logging.getLogger(__name__)

# A normal answer takes two. The limit stops a model that keeps asking for tools.
MAX_MODEL_CALLS = 6

SEARCH_KNOWLEDGE = ToolDefinition(
    name="search_knowledge_base",
    description=(
        "Search the support documents: ticket lifecycle, priorities and response "
        "targets, roles and access, comments, creating tickets, troubleshooting, "
        "FAQ and products."
    ),
    parameters={
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "A complete question in English, for example "
                "'What is the response target for P2?'",
            }
        },
        "required": ["question"],
    },
)

TraceEntry = dict[str, str]


@dataclass(frozen=True)
class TurnContext:
    """What the workflow works with while it handles one message."""

    model: LanguageModel
    knowledge: KnowledgeBase
    tickets: TicketTools
    instructions: str
    # Similar tickets that the user was already asked about in this conversation.
    already_shown: frozenset[int] = frozenset()
    # What the user wrote in this conversation, or None right after being asked for
    # details: whatever the answer was, they are not asked again.
    said: str | None = None
    # Whether the user ever confirmed a change, also in another conversation.
    changed_before: bool = False


class TurnState(TypedDict, total=False):
    """What is known so far while one message is handled."""

    decision: Decision | None
    # First the change that the user confirmed or declined, later a new proposal.
    action: Action | None
    # The conversation as the model sees it.
    steps: Annotated[list[Step], operator.add]
    tools: list[ToolDefinition]
    # Tool calls of the model that are not answered yet.
    calls: list[ToolCall]
    model_calls: int
    draft: str
    # What the model was asked to correct. It is only asked once.
    first_problem: Problem | None
    # The answer before the correction, if it is good enough to be shown.
    uncorrected: tuple[str, dict[int, SearchResult]] | None
    passages: list[SearchResult]
    # Tickets that were read for this message: their titles, their statuses, and what
    # people wrote in them.
    tickets: dict[int, str]
    statuses: dict[int, str]
    quotes: list[str]
    # What was done, in words that the user can read.
    trace: Annotated[list[TraceEntry], operator.add]
    reply: str
    sources: dict[int, SearchResult]
    result: ActionResult


@dataclass(frozen=True)
class TurnResult:
    """The answer to one message."""

    text: str
    trace: list[TraceEntry]
    # Passages that the answer refers to, with the number used in the text.
    sources: dict[int, SearchResult] = field(default_factory=dict)
    # Tickets that the answer mentions.
    tickets: dict[int, str] = field(default_factory=dict)
    # A change that now waits for the user's confirmation.
    proposal: Action | None = None
    # The outcome of a change that the user confirmed.
    result: ActionResult | None = None


def run_turn(
    context: TurnContext,
    steps: list[Step],
    *,
    action: Action | None = None,
    decision: Decision | None = None,
) -> TurnResult:
    """Handle one message, or the user's decision about a proposed change."""
    state: TurnState = {
        "decision": decision,
        "action": action,
        "steps": steps,
        "calls": [],
        "model_calls": 0,
        "first_problem": None,
        "uncorrected": None,
        "passages": [],
        "tickets": {},
        "statuses": {},
        "quotes": [],
        "trace": [],
    }
    final = WORKFLOW.invoke(state, context=context, config={"recursion_limit": 50})
    mentioned = ticket_numbers(final["reply"])
    return TurnResult(
        text=final["reply"],
        trace=final["trace"],
        sources=final.get("sources", {}),
        tickets={k: v for k, v in final["tickets"].items() if k in mentioned},
        proposal=final["action"] if decision is None else None,
        result=final.get("result"),
    )


# --- Steps of the workflow ---------------------------------------------------


def _carry_out(state: TurnState, runtime: Runtime[TurnContext]) -> TurnState:
    """The user said yes: run the change through the MCP server."""
    action = state["action"]
    assert action is not None
    result = carry_out(action, runtime.context.tickets)
    logger.info("action_result tool=%s status=%s", action.tool, result.status)
    return {
        "result": result,
        "reply": result.text,
        "tickets": {result.ticket_id: action.ticket_title} if result.ticket_id else {},
        "trace": [_trace("action", f"Called {action.tool}: {result.status.value}")],
    }


def _drop(state: TurnState) -> TurnState:
    """The user said no."""
    return {"reply": "OK, I won't do that. Nothing was changed."}


def _find_tools(state: TurnState, runtime: Runtime[TurnContext]) -> TurnState:
    """Ask the MCP server which ticket tools it offers."""
    try:
        offered = runtime.context.tickets.list_tools()
    except TicketToolsError:
        entry = _trace("tickets", "The ticket server is not reachable")
        return {"tools": [SEARCH_KNOWLEDGE], "trace": [entry]}
    known = [tool for tool in offered if tool.name in READ_TOOLS | CHANGE_TOOLS]
    return {"tools": [SEARCH_KNOWLEDGE, *known]}


def _ask_model(state: TurnState, runtime: Runtime[TurnContext]) -> TurnState:
    """Let the model answer or choose tools."""
    context = runtime.context
    if state["model_calls"] >= MAX_MODEL_CALLS:
        text = (
            "I could not work this out. Could you ask in a more specific way, for "
            "example with the ticket number? Nothing was changed."
        )
        return _give_up(state, text, _trace("check", "Stopped after too many steps"))
    instructions = context.instructions
    if state["tools"] == [SEARCH_KNOWLEDGE]:
        instructions += NO_TICKET_TOOLS
    try:
        reply = context.model.reply(instructions, state["steps"], state["tools"])
    except LanguageModelError as exc:
        text = (
            "The AI model has reached its usage limit. Please try again "
            f"{_when(exc.wait_seconds)}."
            if exc.limit_reached
            else "I can't answer right now, because the AI model is not available. "
            "You can still use the ticket pages."
        )
        entry = _trace("error", f"AI model: {exc}")
        return _give_up(state, f"{text} Nothing was changed.", entry)
    return {
        "steps": reply.steps,
        "calls": reply.tool_calls,
        "draft": reply.text,
        "model_calls": state["model_calls"] + 1,
    }


def _give_up(state: TurnState, text: str, entry: TraceEntry) -> TurnState:
    """End without another answer from the model."""
    sources: dict[int, SearchResult] = {}
    if state["uncorrected"]:
        # There is an answer. Only its correction is missing.
        text, sources = state["uncorrected"]
    return {"reply": text, "sources": sources, "calls": [], "trace": [entry]}


def _search_knowledge(state: TurnState, runtime: Runtime[TurnContext]) -> TurnState:
    """RAG: find passages for the questions the model asked."""
    passages = list(state["passages"])
    steps: list[Step] = []
    trace: list[TraceEntry] = []
    calls = [call for call in state["calls"] if call.name == SEARCH_KNOWLEDGE.name]
    for call in calls:
        query = str(call.arguments.get("question", ""))
        try:
            found = runtime.context.knowledge.search(query)
        except KnowledgeBaseError:
            message = "The knowledge base cannot be searched right now. Say so."
            steps.append(tool_returned(call, {"error": message}, ok=False))
            trace.append(_trace("error", "The knowledge base could not be searched"))
            continue
        # Numbers stay the same when a second search finds a passage again.
        passages += [passage for passage in found if passage not in passages]
        result: dict[str, Any] = {
            "passages": [
                {
                    "number": passages.index(passage) + 1,
                    "document": passage.source,
                    "text": passage.text,
                }
                for passage in found
            ],
            "note": PASSAGES_FOUND if found else NOTHING_FOUND,
        }
        steps.append(tool_returned(call, result))
        trace.append(
            _trace("knowledge", f"Searched documents: “{query}” ({len(found)} found)")
        )
    return {
        "steps": steps,
        "passages": passages,
        "trace": trace,
        "calls": [call for call in state["calls"] if call not in calls],
    }


def _read_tickets(state: TurnState, runtime: Runtime[TurnContext]) -> TurnState:
    """MCP: read tickets. The server decides what this user may see."""
    tickets, statuses = dict(state["tickets"]), dict(state["statuses"])
    quotes = list(state["quotes"])
    steps: list[Step] = []
    trace: list[TraceEntry] = []
    calls = [call for call in state["calls"] if call.name not in CHANGE_TOOLS]
    for call in calls:
        if call.name not in READ_TOOLS:
            error = {"error": "UNKNOWN_TOOL", "message": f"There is no {call.name}"}
            steps.append(tool_returned(call, error, ok=False))
            continue
        try:
            outcome = runtime.context.tickets.call(call.name, call.arguments)
        except TicketToolsError:
            steps.append(_unavailable(call))
            trace.append(_trace("error", f"{call.name}: no answer from ticket server"))
            continue
        if outcome.ok:
            for ticket in outcome.data.get("tickets", [outcome.data]):
                tickets[ticket["id"]] = ticket["title"]
                statuses[ticket["id"]] = ticket["status"]
                quotes += _written_in(ticket)
            steps.append(tool_returned(call, outcome.data))
        else:
            error = {"error": outcome.error_code, "message": outcome.error}
            steps.append(tool_returned(call, error, ok=False))
        trace.append(
            _trace("tickets", f"{_describe(call)}: {outcome.error_code or 'OK'}")
        )
    return {
        "steps": steps,
        "tickets": tickets,
        "statuses": statuses,
        "quotes": quotes,
        "trace": trace,
        "calls": [call for call in state["calls"] if call not in calls],
    }


def _prepare_change(state: TurnState, runtime: Runtime[TurnContext]) -> TurnState:
    """MCP: check a change and turn it into a question. Nothing is changed here."""
    context = runtime.context
    call, *others = state["calls"]
    tickets, statuses = dict(state["tickets"]), dict(state["statuses"])
    try:
        action = prepare(
            call,
            context.tickets,
            context.knowledge.embed,
            context.already_shown,
            context.said,
        )
    except NotPossibleError as exc:
        answer = tool_returned(call, exc.result, ok=False)
        code = exc.result["error"]
        kind = "details" if code == DETAILS_MISSING else "tickets"
        entry = _trace(kind, f"{call.name} not possible: {code}")
        if "current_status" in exc.result:
            # The ticket was read to find this out, so the answer may mention it.
            tickets[exc.result["ticket_id"]] = exc.result["title"]
            statuses[exc.result["ticket_id"]] = exc.result["current_status"]
    except TicketToolsError:
        answer = _unavailable(call)
        entry = _trace("error", f"{call.name}: no answer from the ticket server")
    else:
        text = question(action)
        if others:
            text += " I can prepare one change at a time, so ask me for the rest after."
        return {
            "action": action,
            "reply": text,
            "calls": [],
            "tickets": tickets
            | {ticket.id: ticket.title for ticket in action.similar}
            | _target(action),
            "trace": [_trace("action", f"Prepared {action.tool}, waiting for a yes")],
        }
    skipped = {"error": "SKIPPED", "message": "Ask for one change at a time"}
    return {
        "steps": [
            answer,
            *(tool_returned(other, skipped, ok=False) for other in others),
        ],
        "tickets": tickets,
        "statuses": statuses,
        "calls": [],
        "trace": [entry],
    }


def _check_answer(state: TurnState, runtime: Runtime[TurnContext]) -> TurnState:
    """Compare the draft with what was really read and done for this message."""
    facts = Facts(
        statuses=state["statuses"],
        quotes=state["quotes"],
        passages=state["passages"],
        changed_before=runtime.context.changed_before,
    )
    problem = find_problem(state["draft"], facts)
    text, sources = numbered_sources(state["draft"], state["passages"])
    if not problem:
        return {"reply": text, "sources": sources}
    if problem.replacement:
        text, sources = problem.replacement, {}
    elif problem.addition:
        text = f"{text}\n\n{problem.addition}"
    first = state["first_problem"]
    if not first:
        return {
            "steps": [
                user_said(f"[Automatic check, not from the user] {problem.hint}")
            ],
            "first_problem": problem,
            "uncorrected": None if problem.replacement else (text, sources),
            "trace": [_trace("check", f"Asked for a correction: {problem.name}")],
        }
    logger.warning("answer_check_failed problem=%s", problem.name)
    entry = _trace("check", f"The correction did not help: {problem.name}")
    if problem.severity > first.severity:
        return _give_up(state, text, entry)
    return {"reply": text, "sources": sources, "trace": [entry]}


# --- Which step comes next ---------------------------------------------------


def _first_step(state: TurnState) -> Literal["carry_out", "drop", "find_tools"]:
    decision = state["decision"]
    if decision == "confirm":
        return "carry_out"
    return "drop" if decision == "cancel" else "find_tools"


def _step_for_open_calls(state: TurnState) -> str | None:
    names = {call.name for call in state["calls"]}
    if SEARCH_KNOWLEDGE.name in names:
        return "search_knowledge"
    if names - CHANGE_TOOLS:
        return "read_tickets"
    return "prepare_change" if names else None


def _after_model(state: TurnState) -> str:
    if "reply" in state:
        return END
    return _step_for_open_calls(state) or "check_answer"


def _after_tools(state: TurnState) -> str:
    if "reply" in state:
        return END
    return _step_for_open_calls(state) or "ask_model"


def _after_check(state: TurnState) -> str:
    return END if "reply" in state else "ask_model"


def _build() -> Any:
    graph = StateGraph(TurnState, context_schema=TurnContext)
    graph.add_node("carry_out", _carry_out)
    graph.add_node("drop", _drop)
    graph.add_node("find_tools", _find_tools)
    graph.add_node("ask_model", _ask_model)
    graph.add_node("search_knowledge", _search_knowledge)
    graph.add_node("read_tickets", _read_tickets)
    graph.add_node("prepare_change", _prepare_change)
    graph.add_node("check_answer", _check_answer)

    tools = ["search_knowledge", "read_tickets", "prepare_change"]
    graph.add_conditional_edges(START, _first_step)
    graph.add_edge("carry_out", END)
    graph.add_edge("drop", END)
    graph.add_edge("find_tools", "ask_model")
    graph.add_conditional_edges(
        "ask_model", _after_model, [*tools, "check_answer", END]
    )
    for tool in tools:
        graph.add_conditional_edges(tool, _after_tools, [*tools, "ask_model", END])
    graph.add_conditional_edges("check_answer", _after_check, ["ask_model", END])
    return graph.compile()


WORKFLOW = _build()


# --- Small helpers -----------------------------------------------------------


def _trace(kind: str, text: str) -> TraceEntry:
    return {"kind": kind, "text": text}


def _when(wait_seconds: int | None) -> str:
    if wait_seconds is None:
        return "in a minute"
    # Longer than this, it is not the limit per minute.
    return f"in {wait_seconds} seconds" if wait_seconds <= 120 else "later"


def _describe(call: ToolCall) -> str:
    arguments = ", ".join(f"{name}={value}" for name, value in call.arguments.items())
    return f"{call.name}({arguments})"


def _written_in(ticket: dict[str, Any]) -> list[str]:
    """Return the texts of a ticket that people wrote."""
    texts = [ticket.get(name, "") for name in ("title", "description", "excerpt")]
    return texts + [comment["message"] for comment in ticket.get("comments", [])]


def _unavailable(call: ToolCall) -> Step:
    message = "The ticket system did not answer. Nothing was read or changed. Say so."
    return tool_returned(call, {"error": "UNAVAILABLE", "message": message}, ok=False)


def _target(action: Action) -> dict[int, str]:
    ticket_id = action.arguments.get("ticket_id")
    return {ticket_id: action.ticket_title} if ticket_id else {}
