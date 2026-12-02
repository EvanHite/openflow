from openflow.cleanup import Cleaner, Target, drift, no_em_dashes, strip_fillers


def test_strip_fillers():
    assert strip_fillers("um, so uh yeah") == "So yeah"
    assert strip_fillers("umbrella and uhm uh") == "Umbrella and"


def test_no_em_dashes():
    assert no_em_dashes("one \u2014 two\u2013three") == "one, two, three"


def test_drift_catches_answers_not_cleanups():
    raw = "What time does the store close on Sundays?"
    assert drift(raw, "What time does the store close on Sundays?") == 0
    assert drift(raw, "The store closes at 6 PM on Sundays, but hours vary by holiday.") > 0.35
    assert drift("let's meet at three no wait four", "Let's meet at 4.") == 0


def test_unreachable_ollama_falls_back_to_raw():
    c = Cleaner("any-model", host="http://127.0.0.1:9", timeout=0.5, min_words=0)
    r = c.clean("um I think we should uh ship it on Friday")
    assert not r.used_model and r.text == "I think we should ship it on Friday"


def test_short_rewrites_are_not_drift(monkeypatch):
    c = Cleaner("any-model", style="s1", min_words=0)
    monkeypatch.setattr(c, "_ask_s1", lambda raw, target: "I'm just going to.")
    assert c.clean("I'm just gonna").used_model


def test_answers_are_drift(monkeypatch):
    c = Cleaner("any-model", style="s1", min_words=0)
    monkeypatch.setattr(c, "_ask_s1", lambda raw, target: "The store usually closes at 6 PM on Sundays, but it depends on the holiday schedule.")
    r = c.clean("What time does the store close on Sundays?")
    assert not r.used_model and r.text == "What time does the store close on Sundays?"


def test_short_phrases_skip_the_model():
    c = Cleaner("any-model", host="http://127.0.0.1:9", min_words=3)
    r = c.clean("uh okay")
    assert r.reason == "short" and r.text == "Okay"


def test_app_hints():
    assert "terminal" in Target("WindowsTerminal.exe").hint()
    assert "code" in Target("Code.exe").hint()
    assert "chat" in Target("chrome.exe", "general | Slack").hint()
    assert Target("chrome.exe", "Wikipedia").hint() == ""
