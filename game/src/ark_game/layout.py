"""How a production line is described.

A layout is a list of facilities (nodes) and the belts or pipes between them (links).
It says what is built and what is connected to what; positions on the map are not part
of it.

Node types
    machine     anything that runs a recipe: production machines, thermal banks, miners,
                pumps. `recipe` is a recipe id from the game pack. `speed` scales the
                recipe rate (0.5 for a miner on a low-purity ore node).
    splitter    1 link in, up to 3 out.
    converger   up to 3 links in, 1 out.
    depot_out   depot pickup port: takes `item` out of the depot, one belt.
    depot_in    depot deposit port: puts whatever arrives into the depot, one belt.
    limiter     lets at most `rate` units per minute through (a conditioner).

A port with no link is allowed: an input nothing supplies gets nothing, a product with
nowhere to go cannot leave, so that machine stands still.

Links
    One belt or pipe from `source` to `target`. Which of the two it is follows from the
    item it carries. `item` is only needed when it cannot be worked out: a machine with
    several products feeding something that is not a machine.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field


class MachineNode(BaseModel):
    id: str
    type: Literal["machine"]
    recipe: str
    speed: float = Field(1.0, gt=0)


class SplitterNode(BaseModel):
    id: str
    type: Literal["splitter"]


class ConvergerNode(BaseModel):
    id: str
    type: Literal["converger"]


class DepotOutNode(BaseModel):
    id: str
    type: Literal["depot_out"]
    item: str


class DepotInNode(BaseModel):
    id: str
    type: Literal["depot_in"]


class LimiterNode(BaseModel):
    id: str
    type: Literal["limiter"]
    rate: float = Field(gt=0)


Node = Annotated[
    MachineNode | SplitterNode | ConvergerNode | DepotOutNode | DepotInNode | LimiterNode,
    Field(discriminator="type"),
]


class Link(BaseModel):
    id: str | None = Field(None, description="Defaults to l0, l1, ... by position.")
    source: str
    target: str
    item: str | None = None


class Layout(BaseModel):
    game: str = Field(description="Game pack id, e.g. endfield-1.7.")
    nodes: list[Node]
    links: list[Link]
