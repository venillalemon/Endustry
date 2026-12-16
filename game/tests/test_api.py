import json
from pathlib import Path

from fastapi.testclient import TestClient

from ark_game.api import app

client = TestClient(app)
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_pack_and_examples_are_served():
    assert client.get("/api/packs").json() == ["endfield-1.7"]
    pack = client.get("/api/packs/endfield-1.7").json()
    assert len(pack["items"]) == 267 and pack["machines"][0]["ports"]
    assert client.get("/api/packs/nope").status_code == 404
    names = client.get("/api/examples").json()
    assert "soft_drink" in names
    assert client.get("/api/examples/soft_drink").json()["game"] == "endfield-1.7"
    assert client.get("/api/examples/..%2Fpyproject").status_code == 404


def test_evaluate_returns_the_report():
    layout = json.loads((EXAMPLES / "parts_and_bottles.json").read_text())
    r = client.post("/api/evaluate", json={"layout": layout})
    assert r.status_code == 200
    body = r.json()
    assert body["depot"]["item_iron_cmpt"] == 15 and body["unique"] is True
    assert {n["id"]: n["utilization"] for n in body["nodes"]}["shaper"] == 0.25


def test_layout_problems_come_back_as_a_list():
    layout = {"game": "endfield-1.7", "nodes": [{"id": "f", "type": "machine", "recipe": "no_such_recipe"}], "links": []}
    r = client.post("/api/evaluate", json={"layout": layout})
    assert r.status_code == 422
    assert any("unknown recipe" in p for p in r.json()["problems"])


def test_invalid_solver_method_is_a_request_error():
    layout = json.loads((EXAMPLES / "seed_loop.json").read_text())
    r = client.post("/api/evaluate", json={"layout": layout, "options": {"method": "typo"}})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "options", "method"]


def test_icons_are_served():
    r = client.get("/icons/endfield-1.7/items/item_iron_ore.webp")
    assert r.status_code == 200 and r.content[:4] == b"RIFF"


def test_editor_positions_are_ignored():
    layout = json.loads((EXAMPLES / "parts_and_bottles.json").read_text())
    layout["positions"] = {n["id"]: {"x": 10, "y": 20} for n in layout["nodes"]}
    assert client.post("/api/evaluate", json={"layout": layout}).json()["depot"]["item_iron_cmpt"] == 15
