"""Offline recall and app isolation through the same entry point that sends follow-ups."""

from io import StringIO

import pytest

from freefall import cli
from freefall.conversation import Conversation
from freefall.providers.fake import FakeProvider
from freefall.recall import MAX_NOTES, Recall, local_scorer


def chat(monkeypatch, tmp_path, lines, *options):
    model = FakeProvider(script=["assistant-only"] * 32)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FREEFALL_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("freefall.providers.get_provider", lambda *a, **kw: model)
    monkeypatch.setattr("sys.stdin", StringIO("\n".join(lines) + "\n"))
    assert cli.main(["chat", "--provider", "fake:test", *options]) == 0
    return [[m.content for m in call["messages"]] for call in model.calls]


def test_only_user_statements_in_this_topic_reach_the_followup(monkeypatch, tmp_path, capsys):
    sent = chat(
        monkeypatch,
        tmp_path,
        [
            "/recall on",
            "项目代号是青松。",
            *["next"] * 8,
            "/notes",
            "/recall 项目代号",
            "/once 项目代号",
            "/new other",
            "项目代号",
            "/switch 1",
            "项目代号",
            "/recall off",
            "项目代号",
            "/recall on",
            "/drop 1",
            "项目代号",
        ],
    )
    assert sent[9] == sent[10] == ["项目代号"]
    assert "青松" in sent[11][-1] and "assistant-only" not in sent[11][-1]
    assert all("青松" not in m for m in sent[11][:-1])
    assert sent[12][-1] == sent[13][-1] == "项目代号"
    assert capsys.readouterr().out.count("1  项目代号是青松。") == 2
    assert not list(tmp_path.iterdir())


def test_opt_in_recall_only_collects_bounded_declarations():
    recall = Recall()
    recall.retire("Our codename is elm.", {})
    assert not recall.notes
    recall.enabled = True
    for line in (
        "My password is example",
        "What is the codename?",
        "我的密钥是示例",
        "我的偏好是什么？",
        "/once 我的代号是私人",
    ):
        recall.retire(line, {})
    assert not recall.notes
    for i in range(MAX_NOTES + 4):
        recall.retire(f"We prefer option {i}.", {})
    assert len(recall.notes) == MAX_NOTES
    assert len(recall.select("option")) == 3
    assert "option 0." not in str(recall.notes)


def test_update_before_eviction_pin_and_purge(monkeypatch, tmp_path):
    sent = chat(
        monkeypatch,
        tmp_path,
        [
            "/recall on",
            "项目代号是旧值。",
            "项目代号改为新值。",
            *["next"] * 8,
            "项目代号",
            "/remember 项目代号=固定值",
            "项目代号",
            "/purge 固定值",
            "项目代号",
        ],
    )
    assert "新值" in sent[10][-1] and "旧值" not in sent[10][-1]
    assert "固定值" in sent[11][-1] and "新值" not in sent[11][-1]
    assert sent[12][-1] == "项目代号"


def test_app_contexts_isolate_history_and_preferences(monkeypatch, tmp_path):
    sent = chat(
        monkeypatch,
        tmp_path,
        [
            "/remember source=ordinary",
            "/app Mail",
            "/remember style=compact",
            "draft",
            "/app Mailspring",
            "other",
            "/app MAIL.exe",
            "continue",
            "/once private",
            "/app-off",
            "normal",
            "/app-drop mail",
            "/app Mail",
            "fresh",
        ],
    )
    assert "compact" in sent[0][-1] and "ordinary" not in sent[0][-1]
    assert sent[1] == ["other"]
    assert sent[2][:2] == ["draft", "assistant-only"] and "compact" in sent[2][-1]
    assert sent[3] == ["private"]
    assert "ordinary" in sent[4][-1] and "compact" not in sent[4][-1]
    assert sent[5] == ["fresh"]


def test_missing_encoder_warns_once_and_keeps_keyword_recall(tmp_path):
    warnings = []
    score = local_scorer(tmp_path, warnings.append)
    memory = Recall()
    memory.enabled = True
    memory.retire("Our database is Postgres.", {})
    for _ in range(2):
        assert memory.select("database", score) == [(1, "Our database is Postgres.")]
    assert len(warnings) == 1


def test_semantic_only_match_and_unrelated_query(monkeypatch, tmp_path):
    def scorer(path, warn):
        return lambda q, notes: [0.86 if "meeting" in q else 0.19] * len(notes)

    monkeypatch.setattr("freefall.chat.local_scorer", scorer)
    sent = chat(
        monkeypatch,
        tmp_path,
        ["/recall on", "Our standup is on Tuesday.", *["next"] * 8, "meeting?", "weather?"],
        "--recall-model",
        str(tmp_path),
    )
    assert "Tuesday" in sent[9][-1] and sent[10][-1] == "weather?"


def test_clear_and_purge_remove_earlier_notes_and_app_data():
    history = Conversation(max_turns=1)
    history.recall.enabled = True
    history.append("Our database is Redis.", "ok")
    history.append("next", "ok")
    history.select_app("Code")
    history.selected.pins.put("database", "Redis")
    assert history.purge("redis") == 2
    assert not history.recall.notes and not history.selected.pins.items
    history.clear()
    assert not history.apps and history.selected is history


@pytest.mark.parametrize("bad", [{"notes": "text"}, {"notes": [42]}, {"enabled": "yes"}, {"notes": ["x"] * 97}])
def test_invalid_recall_data_fails_closed(bad):
    with pytest.raises(ValueError):
        Recall().restore(bad)
