import pytest

from aside import stt
from aside.stt import build_glossary, collapse_repeats


def test_collapse_repeated_sentences():
    t = "I like the first one. I like the first one. I like the first one. Then we go."
    assert collapse_repeats(t) == "I like the first one. Then we go."


def test_collapse_repeated_sentences_ignores_case_and_punct():
    assert collapse_repeats("Okay then! okay then. Okay then?") == "Okay then!"


def test_collapse_repeated_phrase():
    out = collapse_repeats("so the answer is thank you thank you thank you thank you really")
    assert out.count("thank you") == 1
    assert out.startswith("so the answer is")


def test_collapse_single_word_loop():
    out = collapse_repeats("well well well well well that's it")
    assert out.split().count("well") == 1


def test_normal_text_untouched():
    for t in ["What is the time complexity of this loop?",
              "We use a hash map. Then we iterate. Finally we return the result.",
              "That is very, very good.",  # only twice
              "no no"]:
        assert collapse_repeats(t) == t


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setattr(stt, "PROFILE_DIR", tmp_path)
    return tmp_path


def test_glossary_jargon_first_and_filters(profile):
    (profile / "resume.md").write_text(
        "# EXPERIENCE\nJan 2020 - Present\nLed KiCad and SolidWorks work. Built Sparrow. "
        "Wrote CFD tools with ANSYS. Also MATLAB and ABCDEF. PROFESSIONAL EDUCATION\n"
        "Owned Python and Rust.", encoding="utf-8")
    (profile / "notes.txt").write_text("LOX and RP1 tanks", encoding="utf-8")
    (profile / "ignored.pdf").write_text("Zzzzz QQQ", encoding="utf-8")
    g = build_glossary("Reynolds, Nusselt").split(", ")
    assert "MATLAB" not in g and "ABCDEF" not in g and "Jan" not in g and "EXPERIENCE" not in g and "PROFESSIONAL" not in g
    assert "Led" not in g and "Built" not in g and "Owned" not in g
    for j in ["KiCad", "SolidWorks", "CFD", "ANSYS", "LOX", "RP1"]:
        assert j in g
    assert "QQQ" not in g
    jargon = {"KiCad", "SolidWorks", "CFD", "ANSYS", "LOX", "RP1"}
    first_plain = min(i for i, t in enumerate(g) if t in {"Sparrow", "Python", "Rust", "Reynolds", "Nusselt"})
    assert all(g.index(j) < first_plain for j in jargon)


def test_glossary_dedupes_case_insensitively(profile):
    (profile / "a.md").write_text("ANSYS ansys ANSYS", encoding="utf-8")
    assert build_glossary("ANSYS").lower().count("ansys") == 1


def test_glossary_char_limit(profile):
    (profile / "a.md").write_text(" ".join(f"AB{i}C" for i in range(500)), encoding="utf-8")
    g = build_glossary(limit_chars=100)
    assert 0 < len(g) <= 100


def test_glossary_missing_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(stt, "PROFILE_DIR", tmp_path / "nope")
    assert build_glossary("Foo, Bar") == "Foo, Bar"
