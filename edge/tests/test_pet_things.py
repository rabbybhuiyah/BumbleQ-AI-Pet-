"""The names it learns for things, kept for life."""
from pet import things


def test_a_name_is_taken_out_of_an_answer():
    assert things.name_from("it's a lamp") == "lamp"
    assert things.name_from("that is my daughter's doll") == "daughter's doll"
    assert things.name_from("এটা ল্যাম্প") == "ল্যাম্প"
    assert things.name_from("hmm, I don't know") == "hmm, I don't know"
    assert things.name_from("") == ""


def test_things_are_asked_once_and_remembered_for_life(tmp_path):
    file = tmp_path / "things.json"
    t = things.Things(file)
    now = 1000.0
    assert t.should_ask("tv", now) and t.should_ask("chair", now) and not t.should_ask("person", now)
    assert t.learn("tv", "it's our living room TV") == "living room TV"
    assert t.named("tv") == "living room TV" and not t.should_ask("tv", now + 1)
    t.ask("chair", now)
    assert not t.should_ask("chair", now + 1)  # asked about: not again right away
    assert t.should_ask("chair", now + things.ASK_AGAIN + 1)  # but again after a day
