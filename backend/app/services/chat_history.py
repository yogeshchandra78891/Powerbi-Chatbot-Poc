from collections import OrderedDict, deque
from dataclasses import dataclass, field
import re
from threading import Lock
from time import monotonic

from app.schemas import QueryDecision

SESSION_ID_PATTERN = r"^pbi-chat-[a-f0-9]{32}$"
_MAX_SESSIONS = 64
_MAX_MESSAGES = 40
_MAX_CONTEXT_MESSAGES = 6
_IDLE_SECONDS = 3600


@dataclass
class Conversation:
    expires_at: float
    messages: deque[dict[str, str]] = field(default_factory=lambda: deque(maxlen=_MAX_MESSAGES))
    report_messages: deque[dict[str, str]] = field(default_factory=lambda: deque(maxlen=_MAX_CONTEXT_MESSAGES))
    introductory_messages: deque[dict[str, str]] = field(default_factory=lambda: deque(maxlen=_MAX_CONTEXT_MESSAGES))
    dataset_id: str | None = None
    dax: str | None = None
    remembered_name: str | None = None


_histories: OrderedDict[tuple[str, bytes], Conversation] = OrderedDict()
_lock = Lock()


def is_visual_session(session_id: str) -> bool:
    return re.fullmatch(SESSION_ID_PATTERN, session_id) is not None


def _prune() -> None:
    now = monotonic()
    while _histories and next(iter(_histories.values())).expires_at <= now:
        _histories.popitem(last=False)


def begin_exchange(model_id: str, pairing_id: bytes, dataset_id: str | None) -> tuple[Conversation, dict | None]:
    key = (model_id, pairing_id)
    with _lock:
        _prune()
        entry = _histories.get(key)
        if entry is None or entry.dataset_id != dataset_id:
            entry = Conversation(expires_at=monotonic() + _IDLE_SECONDS, dataset_id=dataset_id)
            _histories[key] = entry
            _histories.move_to_end(key)
        while len(_histories) > _MAX_SESSIONS:
            _histories.popitem(last=False)
        context = None
        if entry.report_messages or entry.introductory_messages:
            context = {
                "recent_messages": list(entry.report_messages),
                "introductory_messages": list(entry.introductory_messages),
                "remembered_name": entry.remembered_name,
            }
            if entry.dax is not None:
                context["previous_dax"] = entry.dax
        return entry, context


def append_exchange(
    model_id: str, pairing_id: bytes, entry: Conversation, question: str, answer: str,
    *, conversation_result: QueryDecision | None = None, dax: str | None = None,
) -> None:
    key = (model_id, pairing_id)
    user_message = {"role": "user", "content": question}
    outcome = "The query completed." if dax is not None else "No analysis query ran."
    with _lock:
        if _histories.get(key) is not entry:
            return
        assistant_message = {"role": "assistant", "content": answer[:8000]}
        entry.messages.extend((user_message, assistant_message))
        if conversation_result is None:
            entry.report_messages.extend((user_message, {"role": "assistant", "content": outcome}))
        elif conversation_result.disposition == "introduction":
            entry.introductory_messages.extend((user_message, assistant_message))
            name = conversation_result.introduced_name
            if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question, re.IGNORECASE):
                entry.remembered_name = name
        if dax is not None:
            entry.dax = dax
        entry.expires_at = monotonic() + _IDLE_SECONDS
        _histories.move_to_end(key)


def read_history(model_id: str, pairing_id: bytes) -> list[dict[str, str]]:
    with _lock:
        _prune()
        entry = _histories.get((model_id, pairing_id))
        return list(entry.messages) if entry else []


def clear_history(model_id: str, pairing_id: bytes) -> None:
    with _lock:
        _histories.pop((model_id, pairing_id), None)
