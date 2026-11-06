from app.migration_utils import statement_needed


def test_existing_event_id_column_does_not_skip_missing_unique_index():
    columns = {"event_id", "payload_hash"}
    add_columns = "ALTER TABLE execution_log ADD COLUMN event_id VARCHAR(64) NULL"
    add_index = "CREATE UNIQUE INDEX uk_execution_log_event ON execution_log (execution_id, event_id)"
    assert statement_needed("008_execution_log_reliability.sql", add_columns, columns, set()) is False
    assert statement_needed("008_execution_log_reliability.sql", add_index, columns, set()) is True
    assert statement_needed("008_execution_log_reliability.sql", add_index, columns, {"uk_execution_log_event"}) is False
