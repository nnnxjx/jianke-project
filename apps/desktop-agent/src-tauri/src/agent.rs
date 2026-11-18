use crate::credentials::{self, Credentials};
use anyhow::{Context, Result};
use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{path::PathBuf, sync::Mutex};
use tauri::{AppHandle, Emitter, Manager};
use tokio::time::{sleep, Duration};

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AgentStatus {
    pub binding_status: String,
    pub service_status: String,
    pub agent_status: String,
    pub execution_status: String,
    pub agent_id: Option<String>,
    pub name: Option<String>,
    pub center_url: Option<String>,
    pub receive_enabled: bool,
    pub auto_start_enabled: bool,
    pub last_error: Option<String>,
    pub current_execution: Option<Value>,
}

impl Default for AgentStatus {
    fn default() -> Self {
        Self {
            binding_status: "UNBOUND".into(),
            service_status: "RUNNING".into(),
            agent_status: "OFFLINE".into(),
            execution_status: "IDLE".into(),
            agent_id: None,
            name: None,
            center_url: None,
            receive_enabled: true,
            auto_start_enabled: false,
            last_error: None,
            current_execution: None,
        }
    }
}

#[derive(Default)]
pub struct AgentState {
    pub status: Mutex<AgentStatus>,
    pub credentials: Mutex<Option<Credentials>>,
}

impl AgentState {
    pub fn initialize(&self, app: AppHandle) {
        if let Ok(mut state) = self.status.lock() {
            state.auto_start_enabled = crate::commands::autostart_enabled();
        }
        if let Ok(Some(credentials)) = credentials::load() {
            if let Ok(mut state) = self.status.lock() {
                state.binding_status = "BOUND".into();
                state.agent_id = Some(credentials.agent_id.clone());
                state.name = Some(credentials.name.clone());
                state.center_url = Some(credentials.base_url.clone());
            }
            if let Ok(mut stored) = self.credentials.lock() {
                *stored = Some(credentials.clone());
            }
            self.start_polling(app, credentials);
        }
    }

    pub fn start_polling(&self, app: AppHandle, creds: Credentials) {
        let handle = app.clone();
        tauri::async_runtime::spawn(async move {
            let client = Client::new();
            loop {
                let state = handle.state::<AgentState>();
                let root = creds.base_url.trim_end_matches('/');
                let heartbeat = client.post(format!("{root}/api/v1/agents/{}/heartbeat", creds.agent_id))
                    .json(&json!({"token": creds.token, "capabilities": {"interactiveSession": true}, "browsers": {}})).send().await;
                match heartbeat {
                    Ok(response) if response.status().is_success() => {
                        if let Ok(mut s) = state.status.lock() {
                            s.agent_status = "ONLINE".into();
                            s.last_error = None;
                        }
                    }
                    Ok(response) => {
                        set_error(&state, format!("HTTP_{}", response.status().as_u16()))
                    }
                    Err(error) => set_error(&state, error.to_string()),
                }
                let should_claim = state
                    .status
                    .lock()
                    .map(|status| {
                        status.receive_enabled
                            && status.execution_status == "IDLE"
                            && status.agent_status == "ONLINE"
                    })
                    .unwrap_or(false);
                if should_claim {
                    if let Ok(mut status) = state.status.lock() {
                        status.execution_status = "CLAIMING".into();
                    }
                    let claim_app = handle.clone();
                    let claim_creds = creds.clone();
                    std::thread::spawn(move || {
                        crate::execution::claim_and_run(claim_app, claim_creds);
                    });
                }
                if let Ok(snapshot) = state.status.lock().map(|s| s.clone()) {
                    let _ = handle.emit("agent-status", snapshot);
                }
                sleep(Duration::from_secs(5)).await;
            }
        });
    }
}

fn set_error(state: &AgentState, message: String) {
    if let Ok(mut s) = state.status.lock() {
        s.agent_status = "OFFLINE".into();
        s.last_error = Some(message);
    }
}

pub fn fingerprint() -> Result<String> {
    fingerprint_at(&data_dir()?.join("config").join("machine.fingerprint"))
}

fn fingerprint_at(path: &std::path::Path) -> Result<String> {
    if let Ok(value) = std::fs::read_to_string(&path) {
        let value = value.trim().to_string();
        if value.len() == 64 && value.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            return Ok(value);
        }
    }
    std::fs::create_dir_all(
        path.parent()
            .context("AGENT_USER_DATA_DIRECTORY_UNAVAILABLE")?,
    )?;
    let material = format!(
        "{}:{}",
        std::env::var("COMPUTERNAME").unwrap_or_default(),
        uuid::Uuid::new_v4()
    );
    let value = format!("{:x}", Sha256::digest(material.as_bytes()));
    let temporary = path.with_extension("tmp");
    std::fs::write(&temporary, &value)?;
    std::fs::rename(temporary, path)?;
    Ok(value)
}

pub fn data_dir() -> Result<PathBuf> {
    dirs::data_local_dir()
        .map(|dir| dir.join("RpaAgent"))
        .context("AGENT_USER_DATA_DIRECTORY_UNAVAILABLE")
}

#[cfg(test)]
mod tests {
    use super::{fingerprint_at, AgentStatus};

    #[test]
    fn status_uses_camel_case_desktop_contract() {
        let value = serde_json::to_value(AgentStatus::default()).expect("status serializes");
        assert_eq!(value["bindingStatus"], "UNBOUND");
        assert_eq!(value["executionStatus"], "IDLE");
        assert_eq!(value["receiveEnabled"], true);
        assert_eq!(value["autoStartEnabled"], false);
        assert!(value.get("binding_status").is_none());
    }

    #[test]
    fn machine_fingerprint_is_nonempty() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let path = directory.path().join("config/machine.fingerprint");
        let value = fingerprint_at(&path).expect("machine fingerprint is available");
        assert_eq!(value.len(), 64);
        assert_eq!(fingerprint_at(&path).expect("fingerprint persists"), value);
    }
}
