"""Input and output formats of the evaluator. Nothing here knows about any game.

A production line is a directed graph.

Nodes
    core   transforms. It has named input and output ports, each with a coefficient:
           one run consumes `inputs[p]` units through input port p and produces
           `outputs[p]` units through output port p. It runs at most `rate` times per
           minute. Every port is connected to exactly one edge.
    split  passes one in-edge on to its out-edges, round-robin; a blocked out-edge
           gives its share to the others.
    merge  passes its in-edges on to one out-edge, round-robin; an empty in-edge
           gives its turn to the others.

Edges
    Each edge carries one kind of item from `source` to `target`, at most `cap` units
    per minute (null = unlimited). An end that is a core names the port it plugs into.

All quantities are per minute.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

Coef = Annotated[float, Field(gt=0)]


class Node(BaseModel):
    id: str
    kind: Literal["core", "split", "merge"]
    rate: float | None = Field(None, ge=0, description="X_n: max runs/min; 0 = never runs. Cores only.")
    inputs: dict[str, Coef] = Field({}, description="Cores only: input port -> units consumed per run.")
    outputs: dict[str, Coef] = Field({}, description="Cores only: output port -> units produced per run.")


class Edge(BaseModel):
    id: str
    source: str
    target: str
    cap: float | None = Field(None, gt=0, description="Max units/min; null = unlimited.")
    source_port: str | None = Field(None, description="Output port of the source, when it is a core.")
    target_port: str | None = Field(None, description="Input port of the target, when it is a core.")


class Graph(BaseModel):
    nodes: list[Node]
    edges: list[Edge]


class Options(BaseModel):
    method: Literal["auto", "iterate", "milp"] = Field(
        "auto",
        description="auto: a graph with no cycle (ignoring direction) is computed directly in two "
        "passes, one with a cycle goes to the MILP. iterate: fixed-point iteration only, no "
        "uniqueness check. milp: MILP only.",
    )
    check_unique: bool = Field(
        True,
        description="Find the steady states with the largest and smallest total flow (two MILPs). "
        "If they differ the largest is reported. Without this check a graph with several "
        "steady states returns an arbitrary one.",
    )
    tol: float = Field(1e-9, gt=0)
    time_limit_s: float = Field(30.0, gt=0, description="Per MILP solve.")


class EdgeResult(BaseModel):
    flow: float  # f_e
    offer: float  # o_e: what the source side could send if the target took everything
    accept: float  # a_e: what the target side could take if the source sent everything


class NodeResult(BaseModel):
    throughput: float  # core: runs/min (x_n); split/merge: units/min passing through
    utilization: float | None = None  # core: x_n / X_n (0 for a core with rate 0)
    starved_by: list[str] = []  # core: in-edges that limit it
    blocked_by: list[str] = []  # core: out-edges that limit it


class State(BaseModel):
    """One steady state."""

    residual: float = Field(description="Largest violation of any model equation.")
    edges: dict[str, EdgeResult]
    nodes: dict[str, NodeResult]


class Result(State):
    method: str
    unique: bool | None = Field(
        description="False: several steady states exist; this is the one with the largest "
        "total flow and `lower` the one with the smallest. None: not checked, so this may be "
        "any of them."
    )
    lower: State | None = None
    warnings: list[str] = []


class GraphError(ValueError):
    """The graph is malformed. `problems` lists every issue found."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems
