"""Job types. Each phase registers the background work it needs here.

    @register_job_type("analytics.market_basket")
    def run_basket(ctx: JobContext) -> dict:
        ...
        ctx.progress(1, 3, "Building baskets")
        return {"rules": 120}          # stored in job_runs.result

A handler gets a JobContext, does its work with ctx.db, may report progress, and
returns a JSON-serialisable dict (or None). Raising marks the run FAILED. The
runner commits ctx.db after the handler returns; long handlers may commit along
the way (the clock advance commits once per simulated day).

uses_clock_lock=True makes the type exclusive with every other clock run: the
lock (simulation_state.is_running) is claimed when the job is queued, so a
second request is refused at once with 409, and released when the run ends.

A handler may call ctx.chain(type, params) to queue a follow-up job when it
succeeds (forecasts after an advance). The follow-up records parent_job_id. If
both jobs use the clock lock, the lock passes straight to the follow-up, so no
other clock job can start in between.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session


@dataclass
class JobContext:
    job_id: int
    params: dict[str, Any]
    db: Session
    _report: Callable[[int, int | None, str | None], None] = field(repr=False)
    next_job: tuple[str, dict[str, Any]] | None = None

    def chain(self, job_type: str, params: dict[str, Any] | None = None) -> None:
        """Queue `job_type` after this job succeeds (ignored if it fails)."""
        self.next_job = (job_type, dict(params or {}))

    def progress(self, done: int, total: int | None = None, message: str | None = None) -> None:
        """Record progress; visible to pollers immediately (separate transaction)."""
        self._report(done, total, message)


JobHandler = Callable[[JobContext], dict[str, Any] | None]


@dataclass(frozen=True)
class JobType:
    name: str
    handler: JobHandler
    uses_clock_lock: bool = False
    description: str = ""


_REGISTRY: dict[str, JobType] = {}


def register_job_type(
    name: str, *, uses_clock_lock: bool = False, description: str = ""
) -> Callable[[JobHandler], JobHandler]:
    def decorator(handler: JobHandler) -> JobHandler:
        if name in _REGISTRY and _REGISTRY[name].handler is not handler:
            raise ValueError(f"Job type '{name}' is already registered.")
        _REGISTRY[name] = JobType(name, handler, uses_clock_lock, description)
        return handler

    return decorator


def get_job_type(name: str) -> JobType | None:
    return _REGISTRY.get(name)


def job_types() -> list[JobType]:
    return sorted(_REGISTRY.values(), key=lambda t: t.name)


def clock_job_type_names() -> list[str]:
    return [t.name for t in _REGISTRY.values() if t.uses_clock_lock]

