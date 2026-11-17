use rusqlite::{params, Connection, OptionalExtension, Transaction};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::path::{Path, PathBuf};

const MAX_BYTES: u64 = 64 * 1024 * 1024;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct SpoolLease {
    pub token: String,
    pub generation: i64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PendingLogBatch {
    #[serde(rename = "executionId")]
    pub execution_id: String,
    #[serde(rename = "agentId")]
    pub agent_id: String,
    pub lease: SpoolLease,
    pub entries: Vec<Value>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PendingCompletion {
    #[serde(rename = "executionId")]
    pub execution_id: String,
    #[serde(rename = "agentId")]
    pub agent_id: String,
    pub lease: SpoolLease,
    pub payload: Value,
}

#[derive(Clone)]
pub struct LogSpool {
    path: PathBuf,
}

impl LogSpool {
    pub fn open(path: impl AsRef<Path>) -> Result<Self, String> {
        let path = path.as_ref().to_path_buf();
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).map_err(|_| "LOG_SPOOL_DIRECTORY_FAILED")?;
        }
        let spool = Self { path };
        let conn = spool.connect()?;
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS execution_leases (
                execution_id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                lease_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS logs (
                ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
                execution_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                UNIQUE(execution_id, event_id)
            );
            CREATE TABLE IF NOT EXISTS completions (
                execution_id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                lease_json TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );",
        )
        .map_err(|_| "LOG_SPOOL_SCHEMA_FAILED")?;
        Ok(spool)
    }

    fn connect(&self) -> Result<Connection, String> {
        let conn = Connection::open(&self.path).map_err(|_| "LOG_SPOOL_OPEN_FAILED")?;
        conn.busy_timeout(std::time::Duration::from_secs(10))
            .map_err(|_| "LOG_SPOOL_OPEN_FAILED")?;
        conn.pragma_update(None, "journal_mode", "WAL")
            .map_err(|_| "LOG_SPOOL_OPEN_FAILED")?;
        conn.pragma_update(None, "synchronous", "FULL")
            .map_err(|_| "LOG_SPOOL_OPEN_FAILED")?;
        Ok(conn)
    }

    pub fn register_lease(
        &self,
        execution_id: &str,
        agent_id: &str,
        lease: &SpoolLease,
    ) -> Result<(), String> {
        let raw = serde_json::to_string(lease).map_err(|_| "LOG_SPOOL_SERIALIZE_FAILED")?;
        let conn = self.connect()?;
        let prior: Option<(String, String)> = conn
            .query_row(
                "SELECT agent_id, lease_json FROM execution_leases WHERE execution_id=?1",
                [execution_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        if prior
            .as_ref()
            .is_some_and(|(agent, previous)| agent != agent_id || previous != &raw)
        {
            return Err("LOG_LEASE_CONFLICT".into());
        }
        conn.execute("INSERT OR IGNORE INTO execution_leases(execution_id,agent_id,lease_json) VALUES (?1,?2,?3)", params![execution_id, agent_id, raw])
            .map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
        Ok(())
    }

    pub fn append(&self, execution_id: &str, entry: &Value) -> Result<(), String> {
        let event_id = entry
            .get("eventId")
            .and_then(Value::as_str)
            .ok_or("LOG_EVENT_ID_REQUIRED")?;
        let raw = serde_json::to_string(entry).map_err(|_| "LOG_SPOOL_SERIALIZE_FAILED")?;
        let size = raw.len() as u64;
        let mut conn = self.connect()?;
        let tx = conn.transaction().map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
        let previous: Option<String> = tx
            .query_row(
                "SELECT payload_json FROM logs WHERE execution_id=?1 AND event_id=?2",
                params![execution_id, event_id],
                |row| row.get(0),
            )
            .optional()
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        if let Some(previous) = previous {
            if previous != raw {
                return Err("LOG_EVENT_CONFLICT".into());
            }
            tx.commit().map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
            return Ok(());
        }
        let used: u64 = tx
            .query_row("SELECT COALESCE(SUM(size_bytes),0) FROM logs", [], |row| {
                row.get(0)
            })
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        if used.saturating_add(size) > MAX_BYTES {
            return Err("LOG_SPOOL_FULL".into());
        }
        tx.execute(
            "INSERT INTO logs(execution_id,event_id,payload_json,size_bytes) VALUES (?1,?2,?3,?4)",
            params![execution_id, event_id, raw, size],
        )
        .map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
        tx.commit()
            .map_err(|_| "LOG_SPOOL_WRITE_FAILED".to_string())
    }

    pub fn pending_logs(&self, execution_id: &str, limit: usize) -> Result<Vec<Value>, String> {
        let conn = self.connect()?;
        let mut statement = conn
            .prepare(
                "SELECT payload_json FROM logs WHERE execution_id=?1 ORDER BY ordinal LIMIT ?2",
            )
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        let rows = statement
            .query_map(params![execution_id, limit as i64], |row| {
                row.get::<_, String>(0)
            })
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        rows.map(|row| {
            serde_json::from_str(&row.map_err(|_| "LOG_SPOOL_READ_FAILED")?)
                .map_err(|_| "LOG_SPOOL_CORRUPT".into())
        })
        .collect()
    }

    pub fn pending_log_batches(&self) -> Result<Vec<PendingLogBatch>, String> {
        let conn = self.connect()?;
        let mut statement = conn.prepare("SELECT l.execution_id,e.agent_id,e.lease_json FROM logs l JOIN execution_leases e USING(execution_id) GROUP BY l.execution_id,e.agent_id,e.lease_json ORDER BY MIN(l.ordinal)")
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        let rows = statement
            .query_map([], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, String>(2)?,
                ))
            })
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        let mut result = Vec::new();
        for row in rows {
            let (execution_id, agent_id, lease_json) = row.map_err(|_| "LOG_SPOOL_READ_FAILED")?;
            let lease = serde_json::from_str(&lease_json).map_err(|_| "LOG_SPOOL_CORRUPT")?;
            let entries = self.pending_logs(&execution_id, 100)?;
            result.push(PendingLogBatch {
                execution_id,
                agent_id,
                lease,
                entries,
            });
        }
        Ok(result)
    }

    pub fn acknowledge_logs(&self, execution_id: &str, event_ids: &[String]) -> Result<(), String> {
        let mut conn = self.connect()?;
        let tx = conn.transaction().map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
        for event_id in event_ids {
            tx.execute(
                "DELETE FROM logs WHERE execution_id=?1 AND event_id=?2",
                params![execution_id, event_id],
            )
            .map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
        }
        cleanup_lease(&tx, execution_id)?;
        tx.commit()
            .map_err(|_| "LOG_SPOOL_WRITE_FAILED".to_string())
    }

    pub fn save_completion(
        &self,
        execution_id: &str,
        agent_id: &str,
        lease: &SpoolLease,
        payload: &Value,
    ) -> Result<(), String> {
        self.register_lease(execution_id, agent_id, lease)?;
        let lease_json = serde_json::to_string(lease).map_err(|_| "LOG_SPOOL_SERIALIZE_FAILED")?;
        let payload_json =
            serde_json::to_string(payload).map_err(|_| "LOG_SPOOL_SERIALIZE_FAILED")?;
        let conn = self.connect()?;
        let previous: Option<String> = conn
            .query_row(
                "SELECT payload_json FROM completions WHERE execution_id=?1",
                [execution_id],
                |row| row.get(0),
            )
            .optional()
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        if previous
            .as_ref()
            .is_some_and(|previous| previous != &payload_json)
        {
            return Err("EXECUTION_COMPLETION_CONFLICT".into());
        }
        conn.execute("INSERT OR IGNORE INTO completions(execution_id,agent_id,lease_json,payload_json) VALUES (?1,?2,?3,?4)", params![execution_id, agent_id, lease_json, payload_json])
            .map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
        Ok(())
    }

    pub fn pending_completions(&self) -> Result<Vec<PendingCompletion>, String> {
        let conn = self.connect()?;
        let mut statement = conn.prepare("SELECT execution_id,agent_id,lease_json,payload_json FROM completions ORDER BY rowid")
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        let rows = statement
            .query_map([], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, String>(2)?,
                    row.get::<_, String>(3)?,
                ))
            })
            .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
        rows.map(|row| {
            let (execution_id, agent_id, lease_json, payload_json) =
                row.map_err(|_| "LOG_SPOOL_READ_FAILED")?;
            Ok(PendingCompletion {
                execution_id,
                agent_id,
                lease: serde_json::from_str(&lease_json).map_err(|_| "LOG_SPOOL_CORRUPT")?,
                payload: serde_json::from_str(&payload_json).map_err(|_| "LOG_SPOOL_CORRUPT")?,
            })
        })
        .collect()
    }

    pub fn acknowledge_completion(&self, execution_id: &str) -> Result<(), String> {
        let mut conn = self.connect()?;
        let tx = conn.transaction().map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
        tx.execute(
            "DELETE FROM completions WHERE execution_id=?1",
            [execution_id],
        )
        .map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
        cleanup_lease(&tx, execution_id)?;
        tx.commit()
            .map_err(|_| "LOG_SPOOL_WRITE_FAILED".to_string())
    }
}

fn cleanup_lease(tx: &Transaction<'_>, execution_id: &str) -> Result<(), String> {
    let has_logs: bool = tx
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM logs WHERE execution_id=?1)",
            [execution_id],
            |row| row.get(0),
        )
        .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
    let has_completion: bool = tx
        .query_row(
            "SELECT EXISTS(SELECT 1 FROM completions WHERE execution_id=?1)",
            [execution_id],
            |row| row.get(0),
        )
        .map_err(|_| "LOG_SPOOL_READ_FAILED")?;
    if !has_logs && !has_completion {
        tx.execute(
            "DELETE FROM execution_leases WHERE execution_id=?1",
            [execution_id],
        )
        .map_err(|_| "LOG_SPOOL_WRITE_FAILED")?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::{LogSpool, SpoolLease};
    use serde_json::json;

    #[test]
    fn logs_and_completion_survive_reopen_until_acknowledged() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("spool.sqlite3");
        let lease = SpoolLease {
            token: "lease-secret".into(),
            generation: 3,
        };
        let spool = LogSpool::open(&path).unwrap();
        spool.register_lease("EXEC01", "AGENT01", &lease).unwrap();
        let entry = json!({"eventId":"EVENT01","logSource":"PROCESS","message":"saved"});
        spool.append("EXEC01", &entry).unwrap();
        let completion = json!({"status":"SUCCEEDED","exitCode":0,"output":null});
        spool
            .save_completion("EXEC01", "AGENT01", &lease, &completion)
            .unwrap();
        drop(spool);

        let reopened = LogSpool::open(&path).unwrap();
        let batches = reopened.pending_log_batches().unwrap();
        assert_eq!(batches.len(), 1);
        assert_eq!(batches[0].lease, lease);
        assert_eq!(batches[0].entries, vec![entry]);
        assert_eq!(
            reopened.pending_completions().unwrap()[0].payload,
            completion
        );
        reopened
            .acknowledge_logs("EXEC01", &["EVENT01".into()])
            .unwrap();
        reopened.acknowledge_completion("EXEC01").unwrap();
        assert!(reopened.pending_log_batches().unwrap().is_empty());
        assert!(reopened.pending_completions().unwrap().is_empty());
    }
}
