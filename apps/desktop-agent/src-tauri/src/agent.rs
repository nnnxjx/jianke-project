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
        }
        self.start_polling(app);
    }

    fn start_polling(&self, app: AppHandle) {
        let handle = app.clone();
        tauri::async_runtime::spawn(async move {
            let client = Client::builder()
                .timeout(Duration::from_secs(15))
                .build()
                .expect("heartbeat client");
            loop {
                let state = handle.state::<AgentState>();
                let creds = state.credentials.lock().ok().and_then(|c| c.clone());
                if let Some(creds) = creds {
                    let root = creds.base_url.trim_end_matches('/');
                    let heartbeat = client.post(format!("{root}/api/v1/agents/{}/heartbeat", creds.agent_id))
                    .json(&json!({"token": creds.token, "capabilities": {"interactiveSession": true}, "browsers": {}})).send().await;
                    let result = match heartbeat {
                        Ok(response) if response.status().is_success() => Ok(()),
                        Ok(response) => {
                            let status = response.status().as_u16();
                            let body = response.json::<Value>().await.unwrap_or(Value::Null);
                            Err(
                                if status == 401
                                    && body.get("code").and_then(Value::as_str)
                                        == Some("AGENT_TOKEN_INVALID")
                                {
                                    "AGENT_TOKEN_INVALID".into()
                                } else {
                                    format!("HTTP_{status}")
                                },
                            )
                        }
                        Err(error) => Err(error.to_string()),
                    };
                    state.apply_heartbeat(&creds, result);
                    if state.begin_claim(&creds) {
                        let claim_app = handle.clone();
                        let claim_creds = creds.clone();
                        std::thread::spawn(move || {
                            crate::execution::claim_and_run(claim_app, claim_creds);
                        });
                    }
                }
                if let Ok(snapshot) = state.status.lock().map(|s| s.clone()) {
                    let _ = handle.emit("agent-status", snapshot);
                }
                sleep(Duration::from_secs(5)).await;
            }
        });
    }

    pub fn begin_binding(&self) -> std::result::Result<BindingGuard<'_>, String> {
        let mut status = self.status.lock().map_err(|_| "AGENT_STATE_UNAVAILABLE")?;
        if status.current_execution.is_some() || status.execution_status != "IDLE" {
            return Err("AGENT_BIND_BUSY".into());
        }
        status.execution_status = "REBINDING".into();
        Ok(BindingGuard { state: self })
    }

    pub fn replace_binding(
        &self,
        creds: Credentials,
        persist: impl FnOnce(&Credentials) -> std::result::Result<(), String>,
    ) -> std::result::Result<(), String> {
        let mut stored = self
            .credentials
            .lock()
            .map_err(|_| "AGENT_STATE_UNAVAILABLE")?;
        let mut status = self.status.lock().map_err(|_| "AGENT_STATE_UNAVAILABLE")?;
        if status.execution_status != "REBINDING" {
            return Err("AGENT_BIND_BUSY".into());
        }
        persist(&creds)?;
        status.binding_status = "BOUND".into();
        status.agent_status = "OFFLINE".into();
        status.agent_id = Some(creds.agent_id.clone());
        status.name = Some(creds.name.clone());
        status.center_url = Some(creds.base_url.clone());
        status.last_error = None;
        *stored = Some(creds);
        Ok(())
    }

    fn apply_heartbeat(&self, creds: &Credentials, result: std::result::Result<(), String>) {
        let Ok(stored) = self.credentials.lock() else {
            return;
        };
        let Ok(mut status) = self.status.lock() else {
            return;
        };
        if stored.as_ref() != Some(creds) || status.execution_status == "REBINDING" {
            return;
        }
        match result {
            Ok(()) => {
                status.binding_status = "BOUND".into();
                status.agent_status = "ONLINE".into();
                status.last_error = None;
            }
            Err(error) => {
                if error == "AGENT_TOKEN_INVALID" {
                    status.binding_status = "REVOKED".into();
                    status.last_error =
                        Some("当前机器人已撤销或凭据已失效，请在设置中重新绑定设备".into());
                } else {
                    status.last_error = Some(error);
                }
                status.agent_status = "OFFLINE".into();
            }
        }
    }

    fn begin_claim(&self, creds: &Credentials) -> bool {
        let Ok(stored) = self.credentials.lock() else {
            return false;
        };
        let Ok(mut status) = self.status.lock() else {
            return false;
        };
        if stored.as_ref() != Some(creds)
            || status.binding_status != "BOUND"
            || !status.receive_enabled
            || status.execution_status != "IDLE"
            || status.current_execution.is_some()
            || status.agent_status != "ONLINE"
        {
            return false;
        }
        status.execution_status = "CLAIMING".into();
        true
    }
}

pub struct BindingGuard<'a> {
    state: &'a AgentState,
}

impl Drop for BindingGuard<'_> {
    fn drop(&mut self) {
        if let Ok(mut status) = self.state.status.lock() {
            if status.execution_status == "REBINDING" {
                status.execution_status = "IDLE".into();
            }
        }
    }
}

pub fn fingerprint() -> Result<String> {
    fingerprint_at(&data_dir()?.join("config").join("machine.fingerprint"))
}

pub fn new_binding_fingerprint() -> String {
    format!("{:x}", Sha256::digest(uuid::Uuid::new_v4().as_bytes()))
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
    use super::{fingerprint_at, new_binding_fingerprint, AgentState, AgentStatus};
    use crate::credentials::Credentials;

    fn credentials(id: &str) -> Credentials {
        Credentials {
            base_url: format!("https://{id}.example.com"),
            agent_id: id.into(),
            token: format!("token-{id}"),
            name: id.into(),
            fingerprint: new_binding_fingerprint(),
        }
    }

    fn bound_state(creds: &Credentials) -> AgentState {
        let state = AgentState::default();
        let guard = state.begin_binding().unwrap();
        state.replace_binding(creds.clone(), |_| Ok(())).unwrap();
        drop(guard);
        state.apply_heartbeat(creds, Ok(()));
        state
    }

    #[test]
    fn revoked_device_can_rebind_and_ignore_old_heartbeats() {
        let old = credentials("old");
        let state = bound_state(&old);
        state.apply_heartbeat(&old, Err("AGENT_TOKEN_INVALID".into()));
        assert_eq!(state.status.lock().unwrap().binding_status, "REVOKED");
        assert!(!state.begin_claim(&old));
        let guard = state.begin_binding().unwrap();
        let new = credentials("new");
        let mut saved = None;
        state
            .replace_binding(new.clone(), |value| {
                saved = Some(value.clone());
                Ok(())
            })
            .unwrap();
        drop(guard);
        assert_eq!(saved, Some(new.clone()));
        state.apply_heartbeat(&new, Ok(()));
        state.apply_heartbeat(&old, Err("AGENT_TOKEN_INVALID".into()));
        let status = state.status.lock().unwrap().clone();
        assert_eq!(status.agent_id.as_deref(), Some("new"));
        assert_eq!(
            status.center_url.as_deref(),
            Some("https://new.example.com")
        );
        assert_eq!(status.binding_status, "BOUND");
        assert_eq!(status.agent_status, "ONLINE");
        assert!(status.last_error.is_none());
        assert!(!state.begin_claim(&old));
        assert!(state.begin_claim(&new));
    }

    #[test]
    fn rebind_blocks_claim_and_restores_idle_on_failure() {
        let old = credentials("old");
        let state = bound_state(&old);
        {
            let _guard = state.begin_binding().unwrap();
            assert!(!state.begin_claim(&old));
            assert!(state.begin_binding().is_err());
            state.apply_heartbeat(&old, Err("AGENT_TOKEN_INVALID".into()));
            assert_eq!(state.status.lock().unwrap().binding_status, "BOUND");
        }
        assert_eq!(*state.credentials.lock().unwrap(), Some(old.clone()));
        assert!(state.begin_claim(&old));
        assert!(matches!(state.begin_binding(), Err(code) if code == "AGENT_BIND_BUSY"));
    }

    #[test]
    fn failed_credential_save_preserves_previous_identity() {
        let old = credentials("old");
        let state = bound_state(&old);
        let guard = state.begin_binding().unwrap();
        assert_eq!(
            state
                .replace_binding(credentials("new"), |_| Err(
                    "CREDENTIAL_STORE_UNAVAILABLE".into()
                ))
                .unwrap_err(),
            "CREDENTIAL_STORE_UNAVAILABLE"
        );
        drop(guard);
        assert_eq!(*state.credentials.lock().unwrap(), Some(old));
        assert_eq!(
            state.status.lock().unwrap().agent_id.as_deref(),
            Some("old")
        );
        assert_eq!(state.status.lock().unwrap().execution_status, "IDLE");
    }

    #[test]
    fn running_or_preparing_device_rejects_rebinding() {
        let state = AgentState::default();
        for value in ["CLAIMING", "RUNNING", "PREPARING"] {
            state.status.lock().unwrap().execution_status = value.into();
            assert!(state.begin_binding().is_err());
        }
        state.status.lock().unwrap().execution_status = "IDLE".into();
        state.status.lock().unwrap().current_execution = Some(serde_json::json!({"id":"running"}));
        assert!(state.begin_binding().is_err());
    }

    #[test]
    fn stale_success_does_not_make_new_binding_online() {
        let old = credentials("old");
        let state = bound_state(&old);
        let guard = state.begin_binding().unwrap();
        state
            .replace_binding(credentials("new"), |_| Ok(()))
            .unwrap();
        drop(guard);
        state.apply_heartbeat(&old, Ok(()));
        assert_eq!(state.status.lock().unwrap().agent_status, "OFFLINE");
    }

    #[test]
    fn rebind_uses_a_new_fingerprint_without_rewriting_old_credentials() {
        let old = credentials("old");
        let new = new_binding_fingerprint();
        assert_eq!(new.len(), 64);
        assert_ne!(new, old.fingerprint);
        assert_ne!(new, new_binding_fingerprint());
    }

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
