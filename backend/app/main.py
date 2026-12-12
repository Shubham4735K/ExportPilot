"""FastAPI entry point:  uvicorn app.main:app --reload --app-dir backend  ->  http://localhost:8000/docs"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import errors
from app.api.deps import get_rates
from app.api.routes import router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    get_rates()  # fail fast on bad rate data (RateDataError)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="ExportPilot API",
    version="0.1.0",
    description="Export compliance & incentive assistant. Rules decide; the LLM extracts and explains. "
    "Estimates are based on the notifications loaded in data/corpus. Not legal advice.",
)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_methods=["*"], allow_headers=["*"])
errors.install(app)
app.include_router(router)

