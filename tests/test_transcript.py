import time

from aside.transcript import Transcript


def test_recent_and_last():
    t = Transcript()
    now = time.time()
    t.add("them", "old line", now - 500)
    t.add("me", "second", now - 20)
    t.add("them", "first", now - 30)  # out-of-order insert
    assert t.recent(60) == "[them] first\n[me] second"
    assert "old line" in t.recent(600)
    assert t.recent(600).splitlines()[0] == "[them] old line"
    assert [e["text"] for e in t.last(2)] == ["first", "second"]
    assert t.last(10)[0]["text"] == "old line"
    assert t.recent(0.0001) == ""


def test_entry_shape_and_expiry():
    t = Transcript(keep_seconds=10)
    t.add("them", "stale", time.time() - 100)
    e = t.add("me", "fresh")
    assert set(e) == {"speaker", "text", "ts"}
    assert [x["text"] for x in t.entries] == ["fresh"]
