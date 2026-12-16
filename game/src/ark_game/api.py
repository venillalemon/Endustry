"""HTTP API for the web editor.  Run:  uv run ark-web   (http://localhost:8000)

    GET  /api/packs               pack ids
    GET  /api/packs/{id}          items, machines, recipes
    GET  /api/examples            example layouts
    GET  /api/examples/{id}
    POST /api/evaluate            {layout, options?} -> LayoutReport, or 422 {problems: [...]}
    GET  /icons/{pack}/...        item, machine and logistics icons
    GET  /                        the built editor (frontend/dist), when it exists
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ark_solver import GraphError, Options

from .compile import LayoutError
from .layout import Layout
from .pack import DATA_DIR, GamePack, list_packs, load_pack
from .report import LayoutReport, evaluate_layout

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = ROOT / "examples"
FRONTEND_DIST = Path(os.environ.get("ARK_FRONTEND_DIST", ROOT.parent / "frontend" / "dist"))

app = FastAPI(title="ark-game", version="0.1.0")


class EvaluateRequest(BaseModel):
    layout: Layout
    options: Options | None = None


@app.get("/api/packs")
def packs() -> list[str]:
    return list_packs()


@app.get("/api/packs/{pack_id}")
def pack(pack_id: str) -> GamePack:
    try:
        return load_pack(pack_id)
    except KeyError:
        raise HTTPException(404, f"unknown pack {pack_id}") from None


@app.get("/api/examples")
def examples() -> list[str]:
    return sorted(p.stem for p in EXAMPLES_DIR.glob("*.json"))


@app.get("/api/examples/{example_id}")
def example(example_id: str) -> dict:
    path = EXAMPLES_DIR / f"{example_id}.json"
    if path.parent != EXAMPLES_DIR or not path.is_file():
        raise HTTPException(404, f"unknown example {example_id}")
    return json.loads(path.read_text(encoding="utf-8"))


@app.post("/api/evaluate", response_model=LayoutReport)
def evaluate_endpoint(req: EvaluateRequest):
    try:
        pack_ = load_pack(req.layout.game)
    except KeyError:
        return JSONResponse({"problems": [f"unknown game pack {req.layout.game}"]}, 422)
    try:
        return evaluate_layout(req.layout, pack_, req.options)
    except (LayoutError, GraphError) as err:
        return JSONResponse({"problems": err.problems}, 422)


if (DATA_DIR / "icons").is_dir():
    app.mount("/icons", StaticFiles(directory=DATA_DIR / "icons"), name="icons")
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")


def main() -> None:
    import uvicorn

    uvicorn.run("ark_game.api:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))
