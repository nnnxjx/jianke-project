from __future__ import annotations

from datetime import datetime
import os
from uuid import uuid4

from .repository import RpaPlatformRepository, utc_now
from .scheduling import next_cron_fire_utc
from .shop_directory import ShopDirectoryError


def new_scheduler_owner_id() -> str:
    """Create once per scheduler loop, including workers on the same host."""
    host = os.getenv("HOSTNAME", "api-local")[:64]
    return f"{host}:{os.getpid()}:{uuid4().hex}"


class Scheduler:
    """Deterministic scheduler core; API hosting loop/leader election calls tick()."""

    def __init__(self, repository: RpaPlatformRepository):
        self.repository = repository

    def tick(self, now: datetime | None = None) -> int:
        now = now or utc_now()
        self.repository.recover_expired_leases(now)
        assigned = self.repository.assign_pending_executions(now)
        created = 0
        for plan in self.repository.list_due_plans(now):
            try:
                if plan["trigger_type"] == "SCHEDULED":
                    created += int(self.repository.fire_scheduled_plan(plan["id"], now))
                    continue
                version = self.repository.get_version(plan["process_version_id"])
                if version is not None and version["status"] == "PUBLISHED" and self.repository.active_execution_for_plan(plan["id"]) is None:
                    request_id = f"cron:{plan['id']}:{plan['next_fire_at'].isoformat()}"
                    self.repository.create_execution(plan_id=plan["id"], request_id=request_id, process_version_id=version["id"], artifact_sha256=version["artifact_sha256"], input_snapshot=plan["parameters_json"], scheduled_fire_time=plan["next_fire_at"])
                    created += 1
                # FIRE_ONCE: advance from now, not from the stale occurrence; all missed
                # occurrences are therefore coalesced into at most this one execution.
                next_fire = next_cron_fire_utc(plan["cron_expression"], now)
                self.repository.advance_plan(plan["id"], next_fire, now)
            except ValueError as error:
                if str(error).startswith(('SHOP_', 'NO_AVAILABLE_AGENT')):
                    # Wait for explicit shop/Agent recovery; do not advance or
                    # generate failed executions, and do not block other plans.
                    continue
                raise
            except ShopDirectoryError:
                continue
        return created + assigned
