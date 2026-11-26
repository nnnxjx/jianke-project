from pathlib import Path

import pytest

from app.agent_operations.schema import metadata
from app.migration_utils import MINIMAL_EXECUTION_STATES, PENDING_EXECUTION_STATES, execution_status_011_needed


def test_011_guard_preserves_pending_assignment():
    assert not execution_status_011_needed(MINIMAL_EXECUTION_STATES)
    assert not execution_status_011_needed(PENDING_EXECUTION_STATES)
    assert execution_status_011_needed((*MINIMAL_EXECUTION_STATES, "LOST", "LEASED"))
    with pytest.raises(RuntimeError, match="Unrecognized"):
        execution_status_011_needed((*PENDING_EXECUTION_STATES, "NEW_STATE"))


def test_agent_log_sql_is_additive_and_in_combined_schema():
    migrations = Path(__file__).resolve().parents[2] / "migrations"
    standalone = (migrations / "014_agent_operation_log.sql").read_text(encoding="utf-8")
    combined = (migrations / "rpa_platform_current_mysql.sql").read_text(encoding="utf-8")
    assert standalone.strip() in combined
    assert standalone.count("CREATE TABLE IF NOT EXISTS") == len(metadata.tables) == 2
    assert "operation_id_hash" not in standalone
    assert "source_system, operation_id, created_at, id" in standalone
    assert "ALTER TABLE" not in standalone
    assert "link_evidence_json JSON" in standalone
