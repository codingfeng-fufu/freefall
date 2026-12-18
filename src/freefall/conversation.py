"""Bounded text history for one conversation with one provider."""

from __future__ import annotations

from collections import deque

from freefall.providers import Message


class Conversation:
    """Retain a contiguous suffix of complete exchanges, never half a reply."""

    def __init__(self, max_turns: int = 8, max_chars: int = 24000):
        if max_turns < 1 or max_chars < 1:
            raise ValueError("Conversation limits must be positive")
        self._turns: deque[tuple[str, str]] = deque(maxlen=max_turns)
        self._max_chars = max_chars

    @property
    def turns(self) -> tuple[tuple[str, str], ...]:
        return tuple(self._turns)

    def messages(self, question: str) -> list[Message]:
        messages = []
        for prompt, answer in self._turns:
            messages.append(Message("user", prompt))
            messages.append(Message("assistant", answer))
        messages.append(Message("user", question))
        return messages

    def append(self, question: str, answer: str) -> None:
        if not question.strip() or not answer.strip():
            return
        self._turns.append((question, answer))
        size = sum(len(q) + len(a) for q, a in self._turns)
        while size > self._max_chars:
            old_question, old_answer = self._turns.popleft()
            size -= len(old_question) + len(old_answer)

    def clear(self) -> None:
        self._turns.clear()

    def undo(self) -> bool:
        if not self._turns:
            return False
        self._turns.pop()
        return True
