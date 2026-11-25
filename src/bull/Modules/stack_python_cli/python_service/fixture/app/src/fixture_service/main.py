"""The app shell: the FastAPI app and the composition root."""

from __future__ import annotations

from fastapi import FastAPI

from fixture_service.Modules.counter.counter import MemoryCounter
from fixture_service.Modules.counter.routes import get_counter
from fixture_service.Modules.counter.routes import router as counter_router

app = FastAPI(title="fixture_service")
"""The ASGI app uvicorn serves; the `asgi_app` setting points here."""

_counter = MemoryCounter()
app.dependency_overrides[get_counter] = lambda: _counter
app.include_router(counter_router)
