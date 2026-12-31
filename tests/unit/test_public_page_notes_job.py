"""Preparing the public page's track notes in the background."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from collector.public_page import notes_job
from collector.public_page.notes import LineRow

NOW = datetime(2026, 12, 31, tzinfo=UTC)


def _line(i: int, en: str = "Dark rollers.") -> LineRow:
    return LineRow("artist", f"a{i}", f"Artist {i}", en, None, False, False)


class FakeModel:
    """Answers each request with what *answer* makes of its lines."""

    def __init__(self, answer) -> None:
        self.requests: list[list[dict]] = []
        self._answer = answer
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, *, model, messages, **_):
        lines = json.loads(messages[-1]["content"])["lines"]
        self.requests.append(lines)
        content = self._answer(lines)
        if not isinstance(content, str):
            content = json.dumps({"lines": content})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def test_answers_are_matched_by_id_and_bad_ones_dropped() -> None:
    model = FakeModel(
        lambda lines: [
            {"id": 5, "ru": "Лишняя строка."},
            {"id": 4, "ru": "Я" * 201},
            {"id": 3, "ru": "Still English."},
            {"id": 2, "ru": "  "},
            {"id": 1, "ru": " Глубокий бас. "},
            {"id": "0", "ru": "Тёмные роллеры."},
            {"id": 0},
            "junk",
        ]
    )
    texts = notes_job.translate(model, "m", [_line(i) for i in range(5)])
    assert texts == {
        ("artist", "a1"): ("Dark rollers.", "Глубокий бас."),
        ("artist", "a0"): ("Dark rollers.", "Тёмные роллеры."),
    }
    assert model.requests[0][0] == {"id": 0, "name": "Artist 0", "text": "Dark rollers."}


@pytest.mark.parametrize("answer", ["not json", "[]", '{"lines": 5}', "null"])
def test_a_broken_answer_translates_nothing(answer) -> None:
    assert notes_job.translate(FakeModel(lambda _: answer), "m", [_line(0)]) == {}


def _russian(lines):
    return [{"id": x["id"], "ru": "Роллеры."} for x in lines]


def test_run_counts_then_translates_in_batches_saving_each() -> None:
    store, model = MagicMock(), FakeModel(_russian)
    store.untranslated.return_value = [_line(i) for i in range(90)]
    notes_job.run(store, model, "u1", NOW)
    assert [len(r) for r in model.requests] == [40, 40, 10]
    assert [len(c.args[1]) for c in store.save_translations.call_args_list] == [40, 40, 10]
    names = [c[0] for c in store.mock_calls]
    assert names.index("count_similar") < names.index("untranslated")


def test_a_dead_model_keeps_the_similar_tracks_and_raises() -> None:
    def dead(_):
        raise TimeoutError("model")

    store = MagicMock()
    store.untranslated.return_value = [_line(0)]
    with pytest.raises(TimeoutError):  # the queue tries again
        notes_job.run(store, FakeModel(dead), "u1", NOW)
    store.count_similar.assert_called_once_with("u1", NOW)


def test_nothing_to_translate_asks_nothing() -> None:
    store, model = MagicMock(), FakeModel(_russian)
    store.untranslated.return_value = []
    notes_job.run(store, model, "u1", NOW)
    assert model.requests == []


def test_request_sends_the_message(monkeypatch) -> None:
    sqs = MagicMock()
    monkeypatch.setattr(notes_job, "_build_sqs_client", lambda: sqs)
    monkeypatch.setenv("LABEL_ENRICHMENT_QUEUE_URL", "q")
    notes_job.request("u1")
    (call,) = sqs.send_message.call_args_list
    assert call.kwargs["QueueUrl"] == "q"
    assert notes_job.user_of(call.kwargs["MessageBody"]) == "u1"


def test_a_failed_request_is_only_logged(monkeypatch) -> None:
    monkeypatch.delenv("LABEL_ENRICHMENT_QUEUE_URL", raising=False)
    notes_job.request("u1")


@pytest.mark.parametrize("body", ["{", "[]", '{"run_id": "r"}', '{"type": "page_notes"}'])
def test_other_messages_are_not_ours(body) -> None:
    assert notes_job.user_of(body) is None
