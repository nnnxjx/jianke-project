from datetime import datetime, timedelta
from threading import Event

import pytest
from sqlalchemy import create_engine, event, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

from app.rpa_platform.repository import RpaPlatformRepository
from app.rpa_platform.scheduler import Scheduler, new_scheduler_owner_id
from app.rpa_platform.schema import metadata, scheduler_lock, task_execution, task_plan


def setup_repo():
    engine = create_engine("sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    metadata.create_all(engine)
    return RpaPlatformRepository(engine)


@pytest.fixture
def scheduler_repo(tmp_path):
    # 并发续租必须使用独立连接，不能共享 StaticPool 的单个内存连接。
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'scheduler.sqlite3'}")
    metadata.create_all(engine)
    try:
        yield RpaPlatformRepository(engine)
    finally:
        engine.dispose()


def create_due_plan(repo, name, due):
    process = repo.create_process(code=name, name=name, created_by='alice')
    version = repo.publish_version(process_id=process.id, version='1.0.0', artifact_key='x.zip',
        artifact_sha256='a' * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by='alice')
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id,
        agent_id='A' * 26, name=name, trigger_type='CRON', cron_expression='*/5 * * * *', created_by='alice')
    repo.advance_plan(plan_id, due)
    return plan_id


@pytest.mark.parametrize('delay, expected', [(29, 1), (30, 0), (31, 0)])
def test_acquisition_response_time_counts_toward_local_lease(scheduler_repo, monkeypatch, delay, expected):
    from app.rpa_platform import scheduler as scheduler_module
    repo = scheduler_repo
    clock = [0.0]
    monkeypatch.setattr(scheduler_module, 'monotonic', lambda: clock[0], raising=False)
    due = datetime(2026, 1, 1)
    plan_id = create_due_plan(repo, 'slow-acquire', due)

    def delay_acquisition(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith('INSERT INTO scheduler_lock'):
            clock[0] = delay

    event.listen(repo.engine, 'after_cursor_execute', delay_acquisition)
    assert Scheduler(repo).run_once('leader') == expected
    with repo.engine.connect() as conn:
        assert len(conn.execute(select(task_execution)).all()) == expected
    if not expected:
        assert repo.get_task_plan(plan_id)['next_fire_at'] == due


@pytest.mark.parametrize('response_at, checkpoint_at, expected', [
    (20, 39, 1), (20, 40, 0), (30, 30, 0), (35, 35, 0),
])
def test_renewal_response_preserves_request_deadline(scheduler_repo, monkeypatch, response_at, checkpoint_at, expected):
    from threading import current_thread
    from app.rpa_platform import scheduler as scheduler_module
    repo = scheduler_repo
    clock = [0.0]
    response_ready, confirmed, allow_response = Event(), Event(), Event()
    def monotonic():
        if not response_ready.is_set() and current_thread().name == 'scheduler-lease-renewal':
            clock[0] = 10.0  # 即使线程提前被调度，续租请求起点也保持确定。
        value = clock[0]
        if response_ready.is_set() and current_thread().name == 'scheduler-lease-renewal':
            confirmed.set()
        return value
    monkeypatch.setattr(scheduler_module, 'monotonic', monotonic)
    monkeypatch.setattr(scheduler_module, 'SCHEDULER_RENEW_SECONDS', 0.01)
    due = datetime(2026, 1, 1)
    plan_id = create_due_plan(repo, 'slow-renew', due)

    def delay_queries(conn, cursor, statement, parameters, context, executemany):
        if 'FROM task_plan' in statement and 'task_plan.next_fire_at <=' in statement:
            clock[0] = 10.0  # 续租请求从第 10 秒开始，新截止应为第 40 秒。
            allow_response.set()
            assert confirmed.wait(2)
            clock[0] = checkpoint_at
        if statement.startswith('UPDATE scheduler_lock SET lease_until='):
            assert allow_response.wait(2)
            clock[0] = response_at
            response_ready.set()

    event.listen(repo.engine, 'before_cursor_execute', delay_queries)
    assert Scheduler(repo).run_once('leader') == expected
    with repo.engine.connect() as conn:
        assert len(conn.execute(select(task_execution)).all()) == expected
    if not expected:
        assert repo.get_task_plan(plan_id)['next_fire_at'] == due


def test_blocked_renewal_stops_at_deadline_before_response(scheduler_repo, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import logging
    from app.rpa_platform import scheduler as scheduler_module
    repo = scheduler_repo
    clock = [0.0]
    monkeypatch.setattr(scheduler_module, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(scheduler_module, 'SCHEDULER_RENEW_SECONDS', 0.01)
    due = datetime(2026, 1, 1)
    first = create_due_plan(repo, 'blocked-first', due)
    second = create_due_plan(repo, 'blocked-second', due + timedelta(seconds=1))
    renewing, release_response, stopped = Event(), Event(), Event()

    class StopNotice(logging.Handler):
        def emit(self, record):
            stopped.set()
    notice = StopNotice(level=logging.WARNING)
    logger = logging.getLogger('app.rpa_platform.scheduler')
    logger.addHandler(notice)
    def block_response(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith('UPDATE scheduler_lock SET lease_until='):
            renewing.set()
            assert release_response.wait(3)
        if statement.startswith('INSERT INTO task_execution'):
            assert renewing.wait(2)
            clock[0] = 30.0  # 创建事务已经开始，返回后的检查点必须停止。

    event.listen(repo.engine, 'before_cursor_execute', block_response)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            result = executor.submit(Scheduler(repo).run_once, 'leader')
            try:
                assert stopped.wait(2), '不能等续租请求返回后才发现本地过期'
                assert not result.done()  # 本轮正在收尾，仍等待在途续租。
                with repo.engine.connect() as conn:
                    assert list(conn.execute(select(task_execution.c.plan_id)).scalars()) == [first]
                assert repo.get_task_plan(first)['next_fire_at'] == due
                assert repo.get_task_plan(second)['next_fire_at'] == due + timedelta(seconds=1)
            finally:
                release_response.set()
            assert result.result(timeout=3) == 1
    finally:
        logger.removeHandler(notice)
        event.remove(repo.engine, 'before_cursor_execute', block_response)
    # 迟到的成功响应不能让已停止轮次处理第二个计划。
    with repo.engine.connect() as conn:
        assert list(conn.execute(select(task_execution.c.plan_id)).scalars()) == [first]


def test_long_round_keeps_leadership_beyond_original_lease(scheduler_repo, monkeypatch):
    from threading import current_thread
    from app.rpa_platform import repository as repo_module, scheduler as scheduler_module
    repo = scheduler_repo
    now = [datetime(2026, 12, 8)]
    started = now[0]
    renewed, database_updated = Event(), Event()
    def clock():
        value = (now[0] - started).total_seconds()
        if database_updated.is_set() and current_thread().name == 'scheduler-lease-renewal':
            renewed.set()  # 续租响应已到达截止时间确认点，再推进业务时钟。
        return value
    monkeypatch.setattr(scheduler_module, 'monotonic', clock)
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now[0])
    monkeypatch.setattr(scheduler_module, 'utc_now', lambda: now[0])
    monkeypatch.setattr(scheduler_module, 'SCHEDULER_RENEW_SECONDS', 0.01, raising=False)
    plan_id = create_due_plan(repo, 'long-round', now[0])
    blocked = False

    def hold_due_query(conn, cursor, statement, parameters, context, executemany):
        nonlocal blocked
        if not blocked and 'FROM task_plan' in statement and 'task_plan.next_fire_at <=' in statement:
            blocked = True
            now[0] += timedelta(seconds=20)
            assert renewed.wait(2), 'tick 阻塞期间仍应成功续租'
            now[0] += timedelta(seconds=11)  # 已超过原先 30 秒的租期。
            assert not repo.try_acquire_scheduler_leader('competitor')

    def observe_renewal(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith('UPDATE scheduler_lock') and 'owner_id=' not in statement:
            database_updated.set()

    event.listen(repo.engine, 'before_cursor_execute', hold_due_query)
    event.listen(repo.engine, 'after_cursor_execute', observe_renewal)
    assert Scheduler(repo).run_once('leader') == 1
    assert repo.get_task_plan(plan_id)['next_fire_at'] == datetime(2026, 12, 8, 0, 5)


@pytest.mark.parametrize('failure', ['lost-owner', 'database-error'])
def test_renewal_failure_finishes_started_transaction_but_stops_next_plan(scheduler_repo, monkeypatch, failure):
    import logging
    from app.rpa_platform import repository as repo_module, scheduler as scheduler_module
    repo = scheduler_repo
    now = datetime(2026, 12, 8)
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now)
    monkeypatch.setattr(scheduler_module, 'utc_now', lambda: now)
    monkeypatch.setattr(scheduler_module, 'SCHEDULER_RENEW_SECONDS', 0.01, raising=False)
    first = create_due_plan(repo, 'first', now - timedelta(seconds=1))
    second = create_due_plan(repo, 'second', now)
    inserting, stopped = Event(), Event()

    class StopNotice(logging.Handler):
        def emit(self, record):
            stopped.set()  # 只用于同步；最终断言是数据库中的计划和执行结果。

    notice = StopNotice(level=logging.WARNING)
    logger = logging.getLogger('app.rpa_platform.scheduler')
    logger.addHandler(notice)

    def inject_failure(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith('INSERT INTO task_execution') and not inserting.is_set():
            inserting.set()
            assert stopped.wait(2), '续租失败应通知本轮停止'
        if inserting.is_set() and statement.startswith('UPDATE scheduler_lock SET lease_until='):
            if failure == 'database-error':
                raise RuntimeError('simulated database outage')
            conn.execute(update(scheduler_lock).values(owner_id='new-leader'))

    event.listen(repo.engine, 'before_cursor_execute', inject_failure)
    try:
        assert Scheduler(repo).run_once('leader') == 1
    finally:
        logger.removeHandler(notice)
        event.remove(repo.engine, 'before_cursor_execute', inject_failure)

    with repo.engine.connect() as conn:
        executions = conn.execute(select(task_execution)).mappings().all()
    assert [row['plan_id'] for row in executions] == [first]
    # 已进入的创建事务完成，但该计划的后续推进和下一计划均停止。
    assert repo.get_task_plan(first)['next_fire_at'] == now - timedelta(seconds=1)
    assert repo.get_task_plan(second)['next_fire_at'] == now

    if failure == 'lost-owner':
        # 本轮停止不等于释放新领导的租约，下一轮仍须重新竞争。
        assert Scheduler(repo).run_once('leader') == 0
        with repo.engine.begin() as conn:
            conn.execute(update(scheduler_lock).values(lease_until=now - timedelta(seconds=1)))
    # 新轮次具有独立停止状态，失败不会让调度器永久停摆。
    assert Scheduler(repo).run_once('leader') == 1
    with repo.engine.connect() as conn:
        assert set(conn.execute(select(task_execution.c.plan_id)).scalars()) == {first, second}


def test_round_waits_for_inflight_renewal_before_returning(scheduler_repo, monkeypatch):
    from threading import Thread
    from app.rpa_platform import scheduler as scheduler_module
    repo = scheduler_repo
    plan_id = create_due_plan(repo, 'round-end', datetime(2026, 1, 1))
    monkeypatch.setattr(scheduler_module, 'SCHEDULER_RENEW_SECONDS', 0.01, raising=False)
    renewing, release_renewal, tick_exiting, returned = Event(), Event(), Event(), Event()
    errors = []

    def block_renewal_and_fail_tick(conn, cursor, statement, parameters, context, executemany):
        if 'FROM task_plan' in statement and 'task_plan.next_fire_at <=' in statement:
            assert renewing.wait(2)
            tick_exiting.set()
            raise RuntimeError('simulated tick failure')
        if statement.startswith('UPDATE scheduler_lock SET lease_until='):
            renewing.set()
            assert release_renewal.wait(2)

    event.listen(repo.engine, 'before_cursor_execute', block_renewal_and_fail_tick)
    def run():
        try:
            Scheduler(repo).run_once('leader')
        except Exception as error:
            errors.append(str(error))
        finally:
            returned.set()
    runner = Thread(target=run)
    runner.start()
    try:
        assert tick_exiting.wait(2)
        assert not returned.wait(0.05), '续租未收尾时不应结束本轮并允许下一轮开始'
    finally:
        release_renewal.set()
        runner.join(3)
        event.remove(repo.engine, 'before_cursor_execute', block_renewal_and_fail_tick)
    assert returned.is_set()
    assert errors == ['simulated tick failure']
    assert repo.get_task_plan(plan_id)['next_fire_at'] == datetime(2026, 1, 1)


def test_losing_leadership_does_not_schedule_due_plan(scheduler_repo):
    repo = scheduler_repo
    due = datetime(2026, 1, 1)
    plan_id = create_due_plan(repo, 'loser', due)
    assert repo.try_acquire_scheduler_leader('winner')
    assert Scheduler(repo).run_once('loser') == 0
    assert repo.get_task_plan(plan_id)['next_fire_at'] == due
    with repo.engine.connect() as conn:
        assert conn.execute(select(task_execution)).first() is None


def test_scheduler_creates_one_due_execution_and_advances_cron():
    repo = setup_repo()
    process = repo.create_process(code="cron", name="cron", created_by="alice")
    version = repo.publish_version(process_id=process.id, version="1.0.0", artifact_key="x.zip", artifact_sha256="a" * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by="alice")
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id, agent_id="A" * 26, name="cron", trigger_type="CRON", cron_expression="*/5 * * * *", created_by="alice")
    due = datetime(2026, 1, 1, 0, 0)
    repo.advance_plan(plan_id, due)
    scheduler = Scheduler(repo)
    assert scheduler.tick(due + timedelta(seconds=1)) == 1
    assert scheduler.tick(due + timedelta(seconds=2)) == 0
    with repo.engine.connect() as conn:
        executions = conn.execute(select(task_execution)).mappings().all()
        plan = conn.execute(select(task_plan).where(task_plan.c.id == plan_id)).mappings().one()
    assert len(executions) == 1
    assert plan["next_fire_at"] == datetime(2026, 1, 1, 0, 5)


def test_scheduler_leader_lease_has_single_owner(repo=None):
    repo = setup_repo()
    assert repo.try_acquire_scheduler_leader("pod-a") is True
    assert repo.try_acquire_scheduler_leader("pod-b") is False
    assert repo.try_acquire_scheduler_leader("pod-a") is True


def test_scheduler_renewal_requires_current_unexpired_owner(monkeypatch):
    from app.rpa_platform import repository as repo_module
    repo = setup_repo()
    now = [datetime(2026, 12, 8)]
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now[0])
    assert not repo.renew_scheduler_leader('a')
    assert repo.try_acquire_scheduler_leader('a')
    assert not repo.renew_scheduler_leader('b')
    now[0] += timedelta(seconds=20)
    assert repo.renew_scheduler_leader('a')
    now[0] += timedelta(seconds=10)
    assert not repo.try_acquire_scheduler_leader('b')
    now[0] += timedelta(seconds=20)
    assert not repo.renew_scheduler_leader('a')  # 截止时刻也不允许复活租约。
    assert repo.try_acquire_scheduler_leader('b')
    assert not repo.renew_scheduler_leader('a')


def test_scheduler_owner_is_unique_on_same_host_and_process(monkeypatch):
    monkeypatch.setenv('HOSTNAME', 'same-host')
    first = new_scheduler_owner_id()
    second = new_scheduler_owner_id()
    assert first != second
    assert first.startswith('same-host:')
    monkeypatch.setenv('HOSTNAME', 'x' * 300)
    assert len(new_scheduler_owner_id()) <= 128


def test_expired_scheduler_lease_can_be_taken_over(monkeypatch):
    now = datetime(2026, 12, 7)
    monkeypatch.setattr('app.rpa_platform.repository.utc_now', lambda: now)
    repo = setup_repo()
    assert repo.try_acquire_scheduler_leader('first')
    now += timedelta(seconds=31)
    assert repo.try_acquire_scheduler_leader('second')
    assert not repo.try_acquire_scheduler_leader('first')


def test_scheduler_losing_update_race_returns_false(monkeypatch):
    now = datetime(2026, 12, 7)
    monkeypatch.setattr('app.rpa_platform.repository.utc_now', lambda: now)
    repo = setup_repo()
    assert repo.try_acquire_scheduler_leader('old', lease_seconds=1)
    now += timedelta(seconds=2)
    raced = False

    # Deterministically install the winner after the stale read, before UPDATE.
    def install_winner(conn, cursor, statement, parameters, context, executemany):
        nonlocal raced
        if not raced and statement.startswith('UPDATE scheduler_lock'):
            raced = True
            conn.execute(update(scheduler_lock).values(owner_id='winner', lease_until=now + timedelta(seconds=30)))

    event.listen(repo.engine, 'before_cursor_execute', install_winner)
    assert repo.try_acquire_scheduler_leader('loser') is False
    assert raced
    with repo.engine.connect() as conn:
        assert conn.execute(select(scheduler_lock.c.owner_id)).scalar_one() == 'winner'


def test_scheduler_sqlite_duplicate_insert_is_not_hidden(monkeypatch):
    now = datetime(2026, 12, 7)
    monkeypatch.setattr('app.rpa_platform.repository.utc_now', lambda: now)
    repo = setup_repo()
    raced = False

    # SQLite duplicate keys are deliberately not treated as MySQL 1062.
    def install_winner(conn, cursor, statement, parameters, context, executemany):
        nonlocal raced
        if not raced and statement.startswith('SELECT') and 'FROM scheduler_lock' in statement:
            raced = True
            conn.execute(insert(scheduler_lock).values(lock_name='cron', owner_id='winner',
                lease_until=now + timedelta(seconds=30), updated_at=now))

    event.listen(repo.engine, 'after_cursor_execute', install_winner)
    with pytest.raises(IntegrityError):
        repo.try_acquire_scheduler_leader('loser')
    assert raced
    with repo.engine.connect() as conn:
        assert conn.execute(select(scheduler_lock.c.owner_id)).first() is None


@pytest.mark.parametrize('error_args', [(1062, 'duplicate key'), (1048, 'null column'), ()])
def test_scheduler_mysql_insert_error_rolls_back_before_returning(error_args):
    from pymysql.err import IntegrityError as MysqlIntegrityError

    repo = setup_repo()
    rolled_back = []
    failure = IntegrityError('INSERT scheduler_lock', {}, MysqlIntegrityError(*error_args))

    def fail_insert(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith('INSERT INTO scheduler_lock'):
            raise failure

    event.listen(repo.engine, 'before_cursor_execute', fail_insert)
    event.listen(repo.engine, 'rollback', lambda conn: rolled_back.append(True))
    if error_args and error_args[0] == 1062:
        assert repo.try_acquire_scheduler_leader('loser') is False
    else:
        with pytest.raises(IntegrityError) as raised:
            repo.try_acquire_scheduler_leader('loser')
        assert raised.value is failure
    assert rolled_back == [True]


def test_scheduler_does_not_hide_non_duplicate_insert_error():
    repo = setup_repo()
    with pytest.raises(IntegrityError):
        repo.try_acquire_scheduler_leader(None)


def test_new_cron_plan_uses_next_shanghai_occurrence(monkeypatch):
    repo = setup_repo()
    process = repo.create_process(code="timezone", name="timezone", created_by="alice")
    version = repo.publish_version(process_id=process.id, version="1.0.0", artifact_key="x.zip", artifact_sha256="b" * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by="alice")
    monkeypatch.setattr("app.rpa_platform.repository.utc_now", lambda: datetime(2026, 1, 1, 0, 0))
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id, agent_id="A" * 26, name="nine", trigger_type="CRON", cron_expression="0 9 * * *", created_by="alice")
    assert repo.get_task_plan(plan_id)["next_fire_at"] == datetime(2026, 1, 1, 1, 0)


def test_fire_once_coalesces_all_missed_occurrences():
    repo = setup_repo()
    process = repo.create_process(code="misfire", name="misfire", created_by="alice")
    version = repo.publish_version(process_id=process.id, version="1.0.0", artifact_key="x.zip", artifact_sha256="c" * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by="alice")
    plan_id, _ = repo.create_task_plan(process_id=process.id, process_version_id=version.id, agent_id="A" * 26, name="hourly", trigger_type="CRON", cron_expression="0 * * * *", created_by="alice")
    repo.advance_plan(plan_id, datetime(2026, 1, 1, 0, 0))
    now = datetime(2026, 1, 1, 5, 30)
    assert Scheduler(repo).tick(now) == 1
    assert repo.get_task_plan(plan_id)["next_fire_at"] == datetime(2026, 1, 1, 6, 0)
    assert Scheduler(repo).tick(now) == 0


def test_scheduler_fails_expired_claim_without_requeueing(monkeypatch):
    from app.rpa_platform import repository as repo_module

    repo = setup_repo()
    now = [datetime(2026, 11, 4, 6, 0)]
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now[0])
    process = repo.create_process(code='recover', name='recover', created_by='alice')
    version = repo.publish_version(process_id=process.id, version='1.0.0', artifact_key='x.zip',
        artifact_sha256='e' * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by='alice')
    _, bind_code, _ = repo.create_bind_code('alice')
    agent_id, token = repo.bind_agent(code=bind_code, name='worker', fingerprint='recovery-fp')
    repo.heartbeat_agent(agent_id, token)
    plan_id, version_id = repo.create_task_plan(process_id=process.id, process_version_id=version.id,
        agent_id=agent_id, name='once', trigger_type='IMMEDIATE', created_by='alice')
    execution, _ = repo.create_execution(plan_id=plan_id, request_id='recovery-once',
        process_version_id=version_id, artifact_sha256='e' * 64, input_snapshot={}, actor_id='alice')
    first = repo.claim_execution(agent_id=agent_id, lease_seconds=10)
    assert first[0]['id'] == execution['id']
    now[0] += timedelta(seconds=11)
    assert Scheduler(repo).tick(now[0]) == 0
    second = repo.claim_execution(agent_id=agent_id)
    assert second is None
    row = repo.get_execution(execution['id'])
    assert row['status'] == 'FAILED'
    assert row['error_code'] == 'AGENT_LEASE_EXPIRED'


def test_scheduler_recovers_stale_agent_lease_before_expiry(monkeypatch):
    from app.rpa_platform import repository as repo_module

    repo = setup_repo()
    now = [datetime(2026, 11, 4, 6, 0)]
    monkeypatch.setattr(repo_module, 'utc_now', lambda: now[0])
    process = repo.create_process(code='heartbeat-recovery', name='heartbeat-recovery', created_by='alice')
    version = repo.publish_version(process_id=process.id, version='1.0.0', artifact_key='x.zip',
        artifact_sha256='f' * 64, artifact_size=1, manifest={}, parameter_schema={}, created_by='alice')
    _, code, _ = repo.create_bind_code('alice')
    agent_id, _token = repo.bind_agent(code=code, name='worker', fingerprint='stale-heartbeat-fp')
    plan_id, version_id = repo.create_task_plan(process_id=process.id, process_version_id=version.id,
        agent_id=agent_id, name='once', trigger_type='IMMEDIATE', created_by='alice')
    execution, _ = repo.create_execution(plan_id=plan_id, request_id='heartbeat-recover-once',
        process_version_id=version_id, artifact_sha256='f' * 64, input_snapshot={}, actor_id='alice')
    assert repo.claim_execution(agent_id=agent_id, lease_seconds=600)[0]['id'] == execution['id']
    now[0] += timedelta(seconds=repo_module.AGENT_HEARTBEAT_TIMEOUT_SECONDS + 1)

    assert Scheduler(repo).tick(now[0]) == 0
    assert repo.get_execution(execution['id'])['status'] == 'FAILED'
    assert repo.get_execution(execution['id'])['error_code'] == 'AGENT_LEASE_EXPIRED'
    assert next(agent for agent in repo.list_agents() if agent['id'] == agent_id)['status'] == 'OFFLINE'
