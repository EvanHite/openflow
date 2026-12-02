import tomllib

import pytest

from openflow import config


def test_set_value_keeps_comments_and_other_sections(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text("# top\n[cleanup]\n# about it\nenabled = true\nmodel = \"x\"\n\n[overlay]\nenabled = true\n", encoding="utf-8")
    config.set_value("cleanup.enabled", "false", p)
    text = p.read_text(encoding="utf-8")
    data = tomllib.loads(text)
    assert data["cleanup"]["enabled"] is False and data["overlay"]["enabled"] is True
    assert "# about it" in text


def test_set_value_adds_missing_key_and_section(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text("[speech]\ndevice = \"cpu\"\n", encoding="utf-8")
    config.set_value("speech.unload_after_min", "0", p)
    config.set_value("cleanup.enabled", "true", p)
    data = tomllib.loads(p.read_text(encoding="utf-8"))
    assert data["speech"]["unload_after_min"] == 0 and data["cleanup"]["enabled"] is True


def test_set_value_rejects_bad_values(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text("[cleanup]\nenabled = true\n", encoding="utf-8")
    with pytest.raises(Exception):
        config.set_value("cleanup.model", "not quoted", p)
    assert tomllib.loads(p.read_text(encoding="utf-8"))["cleanup"]["enabled"] is True


def test_defaults_are_instant_and_plain():
    c = config.Config()
    assert c.speech.unload_after_min == 0
    assert c.cleanup.enabled is False
