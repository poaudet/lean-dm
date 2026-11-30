"""tests/test_notes_indicator.py - the Notes tab tells the player when OOC routing is off."""
import dm


def _notes(routing, monkeypatch):
    monkeypatch.setattr(dm.cfg, "_vals", {**dm.cfg._vals, "notes_routing": routing})
    with dm.app.test_client() as c:
        return c.get("/api/notes").get_json()


def test_notes_endpoint_reports_routing_on(monkeypatch):
    assert _notes(True, monkeypatch)["routing"] is True


def test_notes_endpoint_reports_routing_off(monkeypatch):
    assert _notes(False, monkeypatch)["routing"] is False
