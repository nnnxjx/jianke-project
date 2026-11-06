def statement_needed(migration_name: str, statement: str, columns: set[str], indexes: set[str]) -> bool:
    if migration_name != "008_execution_log_reliability.sql":
        return True
    if "ADD COLUMN event_id" in statement and "event_id" in columns:
        return False
    if "uk_execution_log_event" in statement and "uk_execution_log_event" in indexes:
        return False
    return True
