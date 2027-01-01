import json

import pytest

from pet.brain import LEARN, Brain
from pet.memory import Memory


def brain(file, *answers):
    asked, left = [], list(answers)

    def post(body):
        asked.append(body)
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return [answer]
    return Brain("k", post, Memory(file)), asked


def test_what_it_is_taught_survives_a_restart(tmp_path):
    file = tmp_path / "m.json"
    b, asked = brain(file, "Hello Doctor!", '{"remember": ["The owner\'s friend is called ডক্টর."], "forget": []}')
    list(b.talk("Her name is Doctor", []))
    assert b.learn("Her name is Doctor") == (["The owner's friend is called ডক্টর."], 0, {})
    assert asked[1]["messages"][0]["content"] == LEARN and "NEW WORDS:\nHer name is Doctor" in asked[1]["messages"][1]["content"]
    again, asked = brain(file, "Doctor!")
    list(again.talk("Who is my friend?", []))
    assert "1. The owner's friend is called ডক্টর. (since " in asked[0]["messages"][0]["content"]


def test_corrects_forgets_and_does_not_repeat_itself(tmp_path):
    m = Memory(tmp_path / "m.json")
    assert m.change(["The owner likes tea.", "The cat is Mini."]) == ["The owner likes tea.", "The cat is Mini."]
    assert m.change(["the owner likes  TEA."]) == []
    assert m.change(["The owner likes coffee."], [1]) == ["The owner likes coffee."]
    assert [f["fact"] for f in m.facts()] == ["The cat is Mini.", "The owner likes coffee."]
    b, _ = brain(tmp_path / "m.json", '{"remember": [], "forget": [1, 0, 99, "2", true]}')
    assert b.learn("forget the cat") == ([], 1, {})
    assert [f["fact"] for f in m.facts()] == ["The owner likes coffee."]


@pytest.mark.parametrize("failure", [OSError(), "not json", "[]"])
def test_a_lesson_it_could_not_think_about_is_tried_again(tmp_path, failure):
    b, asked = brain(tmp_path / "m.json", failure, '{"remember": ["The owner is called Rabby."]}')
    with pytest.raises((OSError, ValueError)):
        b.learn("my name is Rabby")
    assert b.learn("how are you?")[0] == ["The owner is called Rabby."]
    assert "NEW WORDS:\nmy name is Rabby\nhow are you?" in asked[1]["messages"][1]["content"]
    assert not b._unlearned


def test_a_broken_file_is_kept_for_repair(tmp_path):
    file = tmp_path / "m.json"
    file.write_text('[{"fact": "The owner likes tea."', encoding="utf-8")
    m = Memory(file)
    assert m.facts() == []
    m.change(["The cat is Mini."])
    assert "likes tea" in (tmp_path / "m.broken.json").read_text(encoding="utf-8")
    assert [f["fact"] for f in json.loads(file.read_text(encoding="utf-8"))] == ["The cat is Mini."]
