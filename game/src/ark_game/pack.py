"""Game data pack: items, machines, recipes and a few constants. One JSON file per game version."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, PrivateAttr

DATA_DIR = Path(os.environ.get("ARK_DATA_DIR", Path(__file__).resolve().parents[2] / "data"))


class ItemQty(BaseModel):
    item: str
    qty: float


class Item(BaseModel):
    id: str
    name: dict[str, str] = {}
    kind: str = "solid"  # solid travels on belts; liquid and gas in pipes
    raw: bool = False
    tier: int | None = None
    category: str | None = None


class Ports(BaseModel):
    belt_in: int = 0
    belt_out: int = 0
    pipe_in: int = 0
    pipe_out: int = 0


class Machine(BaseModel):
    id: str
    name: dict[str, str] = {}
    power_w: float = 0.0
    kind: str = "production"
    ports: Ports | None = None  # None: unknown, not checked


class Recipe(BaseModel):
    id: str
    machine: str
    time_s: float = Field(gt=0)
    inputs: list[ItemQty] = []
    outputs: list[ItemQty] = []
    power_out_w: float = 0.0
    tags: list[str] = []
    notes: str | None = None


class GamePack(BaseModel):
    id: str
    game: str = ""
    version: str = ""
    sources: dict[str, str] = {}
    defaults: dict[str, float] = {}
    transport: dict[str, float] = {}  # item kind -> units/min of one belt or pipe
    items: list[Item]
    machines: list[Machine]
    recipes: list[Recipe]
    _cache: dict = PrivateAttr(default_factory=dict)

    def item(self, item_id: str) -> Item | None:
        return self._index("items").get(item_id)

    def machine(self, machine_id: str) -> Machine | None:
        return self._index("machines").get(machine_id)

    def recipe(self, recipe_id: str) -> Recipe | None:
        return self._index("recipes").get(recipe_id)

    def _index(self, field: str) -> dict:
        if field not in self._cache:
            self._cache[field] = {x.id: x for x in getattr(self, field)}
        return self._cache[field]


@lru_cache(maxsize=None)
def load_pack(pack_id: str) -> GamePack:
    path = DATA_DIR / f"{pack_id}.json"
    if path.parent != DATA_DIR or not path.is_file():
        raise KeyError(pack_id)
    return GamePack.model_validate_json(path.read_text(encoding="utf-8"))


def list_packs() -> list[str]:
    return sorted(p.stem for p in DATA_DIR.glob("*.json"))
