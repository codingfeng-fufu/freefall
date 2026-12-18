"""Opt-in Windows chat profiles, scoped to the configured model and endpoint."""

from __future__ import annotations

from pathlib import Path

from .chat_store import ChatStore, Damaged
from .config import Config, split_spec
from .conversation import Conversation, Topics


class Profile:
    def __init__(self, cfg: Config, name: str, *, api_profile: str | None = None):
        if not name.strip() or len(name) > 64 or not name.isprintable():
            raise ValueError("Choose a printable profile name of 1 to 64 characters.")
        vendor, _ = split_spec(cfg.provider)
        scope = ("cli", cfg.provider, cfg.base_url(vendor), name.strip())
        if api_profile is not None:
            scope += ("import", str(Path(api_profile).resolve()))
        self.store = ChatStore(Path(cfg.data_dir) / "chat", scope)

    def load(self) -> Topics:
        data = self.store.load()
        if data is None:
            return Topics()
        try:
            if data["version"] != 1 or type(data["version"]) is not int:
                raise ValueError("Unsupported version")
            rows = data["topics"]
            if not isinstance(rows, list) or not 1 <= len(rows) <= Topics.MAX_TOPICS:
                raise ValueError("Topic count")
            topics = {}
            for row in rows:
                number = row["id"]
                if type(number) is not int or number < 1 or number in topics:
                    raise ValueError("Invalid topic ID")
                topic = Conversation()
                topic.title = row["title"]
                topic.use_last(row["limit"])
                for name, value in row["pins"].items():
                    topic.pins.put(name, value)
                turns = row["turns"]
                if not isinstance(turns, list) or len(turns) > 8:
                    raise ValueError("Invalid history size")
                for pair in turns:
                    if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) for v in pair):
                        raise ValueError("Invalid exchange")
                    topic.append(*pair)
                if len(topic.turns) != len(turns):
                    raise ValueError("Invalid history")
                topics[number] = topic
            return Topics.restore(topics, data["active"], next_id=data.get("next_id"))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            self.store.invalidate()
            raise Damaged("Invalid chat profile. Original retained.") from exc

    def save(self, topics: Topics) -> None:
        rows = [
            {
                "id": number,
                "title": topic.title,
                "limit": topic.limit,
                "pins": topic.pins.items,
                "turns": topic.turns,
            }
            for number, topic in topics.by_id.items()
        ]
        self.store.save({"version": 1, "active": topics.active, "next_id": topics.next_id, "topics": rows})
