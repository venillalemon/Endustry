"""HTTP API.  Run:  uv run uvicorn ark_solver.api:app --reload"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .evaluate import evaluate
from .graph import Graph, GraphError, Options, Result

app = FastAPI(title="ark-solver", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class EvaluateRequest(BaseModel):
    graph: Graph
    options: Options = Options()


@app.post("/evaluate")
def evaluate_endpoint(req: EvaluateRequest) -> Result:
    try:
        return evaluate(req.graph, req.options)
    except GraphError as e:
        raise HTTPException(422, e.problems) from None
