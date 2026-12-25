"""Portal filling against a local fake page: the real portal has not been inspected."""

import json
from pathlib import Path

import pytest

from helper.portal import PortalConfig, differing, load_config, run_portal_job

PAGE = """<!doctype html><html><body>
<input id="title"><input id="venue"><textarea id="description"></textarea>
<script>
setTimeout(() => {{
  {tamper}
  document.body.insertAdjacentHTML('beforeend', '<p id="registration-complete">ok</p>');
}}, {delay});
</script></body></html>"""


def _config(tmp_path: Path, tamper: str = "", delay: int = 800, wait: int = 10) -> PortalConfig:
    page = tmp_path / "portal.html"
    page.write_text(PAGE.format(tamper=tamper, delay=delay))
    return PortalConfig(
        url=page.as_uri(),
        fields={"title": "#title", "venue": "#venue", "description": "#description"},
        readback={"title": "#title", "venue": "#venue"},
        submitted="#registration-complete",
        wait_seconds=wait,
    )


VALUES = {"title": "Git study jam", "venue": "Lab 2", "description": "Bring laptops"}


def test_it_fills_waits_for_the_lead_and_reads_back_a_match(tmp_path: Path) -> None:
    beats = []
    result = run_portal_job({"values": VALUES}, _config(tmp_path), lambda: beats.append(1), True)
    assert result == {"submitted": True, "differs": []}
    assert beats  # a sign of life is sent while waiting


def test_a_changed_field_is_reported_by_name_never_by_value(tmp_path: Path) -> None:
    tamper = "document.getElementById('venue').value = 'Lab 9';"
    result = run_portal_job({"values": VALUES}, _config(tmp_path, tamper), lambda: None, True)
    assert result == {"submitted": True, "differs": ["venue"]}
    assert "Lab" not in json.dumps(result)


def test_it_gives_up_when_the_lead_never_submits(tmp_path: Path) -> None:
    config = _config(tmp_path, delay=60_000, wait=1)
    assert run_portal_job({"values": VALUES}, config, lambda: None, True) == {
        "submitted": False,
        "differs": [],
    }


def test_comparison_ignores_spacing_and_case() -> None:
    assert differing({"a": "Lab  2", "b": "x"}, {"a": " lab 2 ", "b": "y"}) == ["b"]
    assert differing({"a": "x"}, {}) == []  # a field that could not be read is not a mismatch


def test_the_example_config_loads() -> None:
    config = load_config(Path(__file__).parents[1] / "portal.example.json")
    assert config.url.startswith("https://") and "title" in config.fields
    assert config.readback == config.fields and config.wait_seconds == 900


def test_a_missing_key_in_the_config_is_an_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"url": "x"}')
    with pytest.raises(KeyError):
        load_config(bad)
