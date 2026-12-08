from __future__ import annotations

from datetime import datetime
from collections.abc import Callable
import logging
import os
from threading import Event, Thread
from uuid import uuid4

from .repository import RpaPlatformRepository, utc_now
from .scheduling import next_cron_fire_utc
from .shop_directory import ShopDirectoryError

SCHEDULER_LEASE_SECONDS = 30
SCHEDULER_RENEW_SECONDS = 10
logger = logging.getLogger(__name__)


def new_scheduler_owner_id() -> str:
    """Create once per scheduler loop, including workers on the same host."""
    host = os.getenv("HOSTNAME", "api-local")[:64]
    return f"{host}:{os.getpid()}:{uuid4().hex}"


class Scheduler:
    """Deterministic scheduler core; API hosting loop/leader election calls tick()."""

    def __init__(self, repository: RpaPlatformRepository):
        self.repository = repository

    def run_once(self, owner_id: str) -> int:
        """获得领导资格后执行一轮；续租与同步 tick 使用不同线程/连接。"""
        if not self.repository.try_acquire_scheduler_leader(owner_id, SCHEDULER_LEASE_SECONDS):
            return 0
        finished = Event()
        lease_lost = Event()

        def renew() -> None:
            # Event.wait 可被轮次结束立即唤醒，无须额外等待完整的 10 秒。
            while not finished.wait(SCHEDULER_RENEW_SECONDS):
                try:
                    renewed = self.repository.renew_scheduler_leader(owner_id, SCHEDULER_LEASE_SECONDS)
                except Exception:
                    # 只通知协作停止，不尝试终止 tick 正在执行的数据库事务。
                    lease_lost.set()
                    logger.exception("Scheduler 领导租约续租异常，停止本轮后续调度")
                    return
                if not renewed:
                    lease_lost.set()
                    logger.warning("Scheduler 领导租约续租失败，停止本轮后续调度")
                    return

        renewal = Thread(target=renew, name="scheduler-lease-renewal", daemon=True)
        renewal.start()
        try:
            return self.tick(should_continue=lambda: not lease_lost.is_set())
        finally:
            # 等待正在进行的续租退出，旧轮次不会跨到下一轮继续延长租约。
            finished.set()
            renewal.join()

    def tick(self, now: datetime | None = None, *, should_continue: Callable[[], bool] | None = None) -> int:
        # 直接调用 tick 的已有确定时间测试仍可使用；生产入口通过 run_once 提供资格判断。
        can_continue = should_continue or (lambda: True)
        now = now or utc_now()
        if not can_continue():
            return 0
        self.repository.recover_expired_leases(now)
        if not can_continue():
            return 0
        assigned = self.repository.assign_pending_executions(now)
        created = 0
        if not can_continue():
            return assigned
        for plan in self.repository.list_due_plans(now):
            if not can_continue():
                break
            try:
                if plan["trigger_type"] == "SCHEDULED":
                    created += int(self.repository.fire_scheduled_plan(plan["id"], now))
                    continue
                version = self.repository.get_version(plan["process_version_id"])
                if version is not None and version["status"] == "PUBLISHED" and self.repository.active_execution_for_plan(plan["id"]) is None:
                    if not can_continue():
                        break
                    request_id = f"cron:{plan['id']}:{plan['next_fire_at'].isoformat()}"
                    self.repository.create_execution(plan_id=plan["id"], request_id=request_id, process_version_id=version["id"], artifact_sha256=version["artifact_sha256"], input_snapshot=plan["parameters_json"], scheduled_fire_time=plan["next_fire_at"])
                    created += 1
                # FIRE_ONCE: advance from now, not from the stale occurrence; all missed
                # occurrences are therefore coalesced into at most this one execution.
                next_fire = next_cron_fire_utc(plan["cron_expression"], now)
                # 创建执行和推进时间仍是原有的两个事务，失锁后不再启动后者。
                if not can_continue():
                    break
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
