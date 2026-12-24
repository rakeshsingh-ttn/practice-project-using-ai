"""Compares the model's draft with what was really read and done for a message.

The model cannot change anything: the application does it after the user's "yes", writes
the report about it and marks it as done. So a draft that reports a change, or a status
that does not fit the ticket, goes back to the model once.

If the report is still there, it may be true, because support can have closed the ticket
yesterday. So the answer is kept, and the application adds what it knows for certain.
Only "I have closed your ticket" is replaced, and only if the user never confirmed a
change.

The check knows English phrases, and no list of phrases is complete. It makes answers
better, but it is not what protects the tickets: that is the user's confirmation.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.assistant.knowledge import SearchResult


@dataclass(frozen=True)
class Facts:
    """What the application knows for certain when it checks a draft."""

    # The tickets that were read for this message, with their status.
    statuses: dict[int, str] = field(default_factory=dict)
    # What people wrote in these tickets. The model may repeat it.
    quotes: list[str] = field(default_factory=list)
    # The passages that were found for this message.
    passages: list[SearchResult] = field(default_factory=list)
    # Whether the user ever confirmed a change, also in another conversation.
    changed_before: bool = False


@dataclass(frozen=True)
class Problem:
    """Something in a draft that does not fit the facts."""

    name: str
    # 4 is the worst.
    severity: int
    # Sent to the model once, so that it can correct its draft.
    hint: str
    # If the draft still has the problem, this is shown below it.
    addition: str = ""
    # Or this is shown instead of it.
    replacement: str = ""


_CHANGE_HINT = (
    "Your answer says that something was created, changed or sent, but nothing was "
    "done for this message. To change something, call the tool. If you mean something "
    "that was done before, say who did it or when. Write the answer again."
)
_NOTHING_NEW = "Nothing new was created, changed or sent with this message."
FALSE_CLAIM = Problem(
    name="it claimed a change that did not happen",
    severity=4,
    hint=_CHANGE_HINT,
    replacement=f"{_NOTHING_NEW} What would you like me to do?",
)
UNCLEAR_CLAIM = Problem(
    name="it reported a change without saying who made it",
    severity=2,
    hint=_CHANGE_HINT,
    addition=f"{_NOTHING_NEW} I always ask you to confirm a change first.",
)
WRONG_STATUS = Problem(
    name="it gave a ticket status that was not read",
    severity=3,
    hint=(
        "Your answer gives a ticket status that you did not read for this message. It "
        "may have changed. Read the ticket with get_ticket_details, name its number "
        "and use exactly the status you get. To change a status, call the tool."
    ),
    addition=(
        "I could not confirm this status, and nothing was changed just now. The ticket "
        "list shows the current status."
    ),
)
NO_SOURCE = Problem(
    name="it did not name its source",
    severity=1,
    hint=(
        "Your answer does not name a passage that you looked up for this message. Call "
        "search_knowledge_base if you have not done so, and put the passage number "
        "after each fact, like [1]. If the passages do not contain the answer, say "
        "that the knowledge base does not cover it."
    ),
)


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


_ADVERB = r"(?:\w+ly |just |now |also |already |still )*"
_STATUS_NAMES = "open|in progress|resolved|closed|cancell?ed"
_CHANGED = (
    "created|opened|submitted|added|posted|updated|changed|deleted|logged|raised"
    "|registered|removed|reopened"
)
# The model cannot do these either.
_PASSED_ON = "assigned|escalated|forwarded|informed|notified|passed|reported|sent"
_DONE = (
    rf"{_ADVERB}(?:{_CHANGED}|{_PASSED_ON}|resolved|closed|cancell?ed|marked|moved"
    r"|processed|reset|set)\b"
)
# These words begin another statement: "a ticket that has been closed", "support says it
# was closed", "close it once it is resolved", "I see your ticket is open and assigned"
_NEW_CLAUSE = (
    r"(?:that|which|who|if|when|once|soon|after|before|until|unless|whether|says?|said"
    r"|states?|wrote|is|are|was|were|has|have|can|could|may|might|must|should|will"
    r"|would)\b"
)
# "I have added it", "We checked it and closed it", "Done!", but not "I have changed
# nothing", "I found closed tickets" or "I see you opened a ticket and added a comment".
# A small "i" is the Polish word for "and".
_I_DID = _words(
    r"\b(?-i:I|[Ww]e)(?:['’]ve| have)?"
    rf"(?:(?: (?!you\b|{_NEW_CLAUSE})[\w#]+){{1,8}} and)?"
    rf" {_DONE}(?! (?:no|nothing|tickets)\b(?! #))"
    r"|^(?:all |it['’]s )?done\b"
)
# "Your ticket about the refund has been closed", "It is now Closed", "Ticket closed"
_IT_WAS = _words(
    r"(?:(?<![\w#])(?:it|priority|status|(?:tickets?|comments?|requests?|#\d+)"
    rf"(?: (?!{_NEW_CLAUSE})[^\s:]+){{0,8}}?)"
    rf" (?:(?:has|have) {_ADVERB}been|is|are|was|were)"
    r"|(?:^|: )(?:(?:your|the|a|new) )*(?:ticket|comment|status)(?: #\d+)?"
    rf"(?= {_ADVERB}\w+(?:[.!,:]|$| to\b)))"
    rf" {_ADVERB}(?:\w+ and |(?:changed|marked|moved|set|updated) (?:as|to) )?"
    rf"(?P<what>{_CHANGED}|{_STATUS_NAMES}|(?<=been )set)\b"
)
# "It is closed" tells a status. "It is now closed" and "it was closed" tell a change.
_PRESENT = _words(r"\b(?:is|are) (?!now)")
# "Your problem has been forwarded", "The details were added to your ticket"
_PASSED = _words(
    rf"\b(?:(?:has|have) {_ADVERB}been|was|were) "
    rf"(?P<what>{_PASSED_ON}|added to (?:the |your )?ticket)\b"
)
# With a capital letter, "Open" is not the verb.
_CAPITAL_STATUS = r"(?P<status>Open|In Progress|Resolved|Closed|Cancell?ed)\b"
_STATUS = re.compile(rf"\b{_CAPITAL_STATUS}")
# "#5 Printer is offline (Open)", "#5 – Open", or "Status: Open" below the number
_LISTED = re.compile(
    r"#(?P<number>\d{1,18})" rf"|(?:\(|\b[Ss]tatus: |(?<=\S) [-–—] ){_CAPITAL_STATUS}"
)
# The statuses that a word can stand for. "It is still open" is also right for a ticket
# that is In Progress, and a Closed ticket has been resolved.
_FITTING = {
    "open": {"Open", "In Progress"},
    "in progress": {"In Progress"},
    "resolved": {"Resolved", "Closed"},
    "closed": {"Closed"},
    "cancelled": {"Cancelled"},
    "canceled": {"Cancelled"},
}

# Each part of a sentence is checked alone: "Nothing was deleted, but it was closed."
# "I checked and closed it" is one part, because the same person did both. So is
# "Yesterday, it was closed".
_NEXT_PART = _words(rf"[,;]\s| [-–—] | (?:but|so) | and (?!{_DONE})")
_INTRODUCTION = _words(
    r"^((?:according to|at|earlier|in|on|previously|yesterday|\w+ \w+ ago)\b[^,]*),"
)
# Before the verb, these words make it something else than a report.
_NOT_REPORTED = _words(
    r"\b(?:if|when|once|soon as|after|before|until|unless|whether)\b"
    r"|\b(?:nothing|no|none|neither|nor|not|cannot)\b|n['’]t\b"
    r"|\b(?:according to|said|says|wrote)\b"
    # "The latest update from support is that", "Comment from Bob:"
    r"|\b(?:comments?|support|updates?)\b.{0,200}?(?:\bthat\b|:)"
)
_DATE = (
    r"(?:\d|(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:janu|febru)ary|march|april"
    r"|may|june|july|august|(?:septem|octo|novem|decem)ber)"
)
# A report that says who did it or when is not about this moment.
_WHO_OR_WHEN = _words(
    r"\bby (?:an?|our|support|the|you|your|(?-i:[A-Z])\w+)\b"
    r"|\b(?:ago|earlier|previously|yesterday)\b|(?<!#)\b20\d\d\b"
    rf"|\b(?:at|in|on|since) (?:the )?{_DATE}"
    rf"|\b(?:last|previous) (?:{_DATE}|chat|conversation|message|month|night|time|week)"
)
# What follows is about something else: "a ticket about the outage on Monday"
_DETAIL = _words(r"\b(?:about|because|from|that|which|who)\b")
_TICKET = re.compile(r"#(\d{1,18})")
_QUOTE = re.compile(r"“[^“”\n]*”|\"[^\"\n]*\"")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?!\[)|\n")
_NOT_COVERED = _words(r"\b(?:cannot|not|no|unable|unavailable|only)\b|n['’]t\b")
_CITATION = re.compile(
    r"(?P<before>\w?)(?P<space> ?)\[(?P<numbers>\d{1,2}(?:\s*,\s*\d{1,2})*)\]"
)


def find_problem(draft: str, facts: Facts) -> Problem | None:
    """Return the most serious problem of the draft, or None."""
    text = _own_words(draft, facts)
    problems = [*_check_lists(text, facts), *_check_sources(draft, facts)]
    for sentence in _SENTENCE_END.split(text):
        problems += _check_sentence(sentence, facts)
    return max(problems, key=lambda problem: problem.severity, default=None)


def _plain(text: str) -> str:
    """Return a text without Markdown and with simple spaces."""
    return re.sub(r"[^\S\n]+", " ", re.sub(r"[*`]", "", text))


def _own_words(draft: str, facts: Facts) -> str:
    """Return the draft without Markdown and without what somebody else wrote."""
    text = _plain(draft)
    for source in [*facts.quotes, *(passage.text for passage in facts.passages)]:
        for sentence in _SENTENCE_END.split(_plain(source)):
            copied = sentence.strip("- .!?")
            if len(copied.split()) > 2:
                text = text.replace(copied, "“…”")

    # The "#4711" that somebody wrote in a ticket can be the number of an order.
    foreign = ticket_numbers("\n".join(facts.quotes)) - facts.statuses.keys()

    def keep_ticket(number: re.Match[str]) -> str:
        return "“…”" if int(number[1]) in foreign else number[0]

    def keep_status(quote: re.Match[str]) -> str:
        content = quote[0][1:-1]
        return content if _STATUS.fullmatch(content) else "“…”"

    return _QUOTE.sub(keep_status, _TICKET.sub(keep_ticket, text))


def _check_sources(draft: str, facts: Facts) -> Iterator[Problem]:
    """An answer from the documents needs a number, and the number a passage."""
    text, sources = numbered_sources(draft, facts.passages)
    if sources:
        return
    # A number without a passage was copied from an earlier answer or made up.
    is_made_up = text != draft
    is_policy = facts.passages and not facts.statuses
    states_nothing = _NOT_COVERED.search(draft) or all(
        sentence.endswith("?") for sentence in _SENTENCE_END.split(draft.strip())
    )
    if is_made_up or (is_policy and not states_nothing):
        yield NO_SOURCE


def _check_lists(text: str, facts: Facts) -> Iterator[Problem]:
    """Compare "#5 Printer is offline (Open)" and "Status: Open" with the tickets."""
    number = None
    for found in _LISTED.finditer(text):
        if found["number"]:
            number = int(found["number"])
        elif number is not None:
            if facts.statuses.get(number) not in _FITTING[found["status"].lower()]:
                yield WRONG_STATUS
        elif not (facts.passages or _is_read(found["status"], facts)):
            yield WRONG_STATUS


def _check_sentence(sentence: str, facts: Facts) -> Iterator[Problem]:
    """Compare what a sentence says about changes and statuses with the facts."""
    has_source = bool(facts.passages and _CITATION.search(sentence))
    for part in _NEXT_PART.split(_INTRODUCTION.sub(r"\1", sentence)):
        numbers = ticket_numbers(part)
        status = _STATUS.search(part)
        if status and numbers - facts.statuses.keys() and _is_report(part, status):
            yield WRONG_STATUS
        claim, report = _I_DID.search(part), _IT_WAS.search(part)
        if not report and not facts.statuses:
            # Otherwise "Your refund has been sent" is news from the ticket.
            report = _PASSED.search(part)
        if claim and _is_report(part, claim):
            # After a colon or a quotation mark, "I" can be somebody else.
            is_quoted = re.search(r":|['‘]$", part[: claim.start()])
            is_unclear = facts.changed_before or is_quoted
            yield UNCLEAR_CLAIM if is_unclear else FALSE_CLAIM
        elif report and _is_report(part, report):
            is_general = has_source and not re.search(r"\byour\b", part, re.I)
            if not facts.statuses and _PRESENT.search(report[0]):
                # "When you create a ticket, your ticket is Open."
                is_general = bool(facts.passages)
            if numbers or not is_general:
                yield from _check_report(report, numbers, facts)


def _is_report(part: str, found: re.Match[str]) -> bool:
    """Tell whether this part of a sentence says that something happened just now."""
    before, after = part[: found.start()], _DETAIL.split(part[found.end() :])[0]
    return not (
        part.endswith("?")
        or _NOT_REPORTED.search(before)
        or _WHO_OR_WHEN.search(before)
        or _WHO_OR_WHEN.search(after)
    )


def _check_report(
    report: re.Match[str], numbers: set[int], facts: Facts
) -> Iterator[Problem]:
    """Check "it was created" and "it is closed", which may be true."""
    word = report["what"].lower()
    if word not in _FITTING:
        yield UNCLEAR_CLAIM
    elif numbers:
        if any(facts.statuses.get(number) not in _FITTING[word] for number in numbers):
            yield WRONG_STATUS
    elif not _is_read(word, facts):
        yield WRONG_STATUS
    elif len(facts.statuses) > 1 and not _PRESENT.search(report[0]):
        # One of these tickets was closed, but is it the one that the user means?
        yield UNCLEAR_CLAIM


def _is_read(status: str, facts: Facts) -> bool:
    """Tell whether any ticket that was read has this status."""
    return not _FITTING[status.lower()].isdisjoint(facts.statuses.values())


def ticket_numbers(text: str) -> set[int]:
    """Return the tickets that a text mentions, for example 5 for "#5"."""
    return {int(number) for number in _TICKET.findall(text)}


def numbered_sources(
    text: str, passages: list[SearchResult]
) -> tuple[str, dict[int, SearchResult]]:
    """Return the cited passages, and the text without numbers that do not exist."""
    sources: dict[int, SearchResult] = {}

    def keep_valid(match: re.Match[str]) -> str:
        numbers = [int(number) for number in re.findall(r"\d+", match["numbers"])]
        valid = [number for number in numbers if 1 <= number <= len(passages)]
        if not valid:
            # In "items[0]", the brackets belong to the word.
            is_code = match["before"] and not match["space"]
            return match[0] if is_code else match["before"]
        sources.update({number: passages[number - 1] for number in valid})
        cited = "".join(f"[{number}]" for number in valid)
        return f"{match['before']}{match['space']}{cited}"

    return _CITATION.sub(keep_valid, text), dict(sorted(sources.items()))
