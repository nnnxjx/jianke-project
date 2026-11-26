MINIMAL_EXECUTION_STATES = ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED")
PENDING_EXECUTION_STATES = ("PENDING_ASSIGNMENT", *MINIMAL_EXECUTION_STATES)
LEGACY_EXECUTION_STATES = {"LEASED", "PREPARING", "CANCELLING", "LOST", "VERSION_UNAVAILABLE"}


def execution_status_011_needed(enums) -> bool:
    if set(enums or ()) in (set(MINIMAL_EXECUTION_STATES), set(PENDING_EXECUTION_STATES)):
        return False
    allowed = set(MINIMAL_EXECUTION_STATES) | LEGACY_EXECUTION_STATES
    if enums and set(MINIMAL_EXECUTION_STATES) <= set(enums) <= allowed:
        return True
    raise RuntimeError("Unrecognized task_execution.status ENUM; review the legacy schema before migration 011")


def statement_needed(migration_name: str, statement: str, columns: set[str], indexes: set[str]) -> bool:
    if migration_name != "008_execution_log_reliability.sql":
        return True
    if "ADD COLUMN event_id" in statement and "event_id" in columns:
        return False
    if "uk_execution_log_event" in statement and "uk_execution_log_event" in indexes:
        return False
    return True
