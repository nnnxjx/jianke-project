use crate::{
    agent::{self, AgentState, AgentStatus},
    credentials::{self, Credentials},
};
use reqwest::Client;
use serde_json::{json, Value};
use tauri::State;

#[tauri::command]
pub fn get_agent_status(state: State<'_, AgentState>) -> Result<AgentStatus, String> {
    state
        .status
        .lock()
        .map(|s| s.clone())
        .map_err(|_| "AGENT_STATE_UNAVAILABLE".into())
}

#[tauri::command]
pub async fn get_agent_history(state: State<'_, AgentState>) -> Result<Vec<Value>, String> {
    let creds = state
        .credentials
        .lock()
        .map_err(|_| "AGENT_STATE_UNAVAILABLE")?
        .clone()
        .ok_or("AGENT_NOT_BOUND")?;
    let client = Client::new();
    let root = creds.base_url.trim_end_matches('/');
    let response = client
        .get(format!("{root}/api/v1/executions"))
        .query(&[("agentId", creds.agent_id.as_str()), ("limit", "100")])
        .send()
        .await
        .map_err(|_| "EXECUTION_HISTORY_UNAVAILABLE")?;
    if !response.status().is_success() {
        return Err(format!(
            "EXECUTION_HISTORY_HTTP_{}",
            response.status().as_u16()
        ));
    }
    let mut items = response
        .json::<Value>()
        .await
        .map_err(|_| "EXECUTION_HISTORY_INVALID")?
        .get("items")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let response = client
        .get(format!("{root}/api/v1/task-plans"))
        .send()
        .await
        .map_err(|_| "TASK_PLAN_HISTORY_UNAVAILABLE")?;
    if response.status().is_success() {
        let plans = response
            .json::<Value>()
            .await
            .ok()
            .and_then(|body| body.get("items").and_then(Value::as_array).cloned())
            .unwrap_or_default();
        let names = plans
            .iter()
            .filter_map(|plan| {
                Some((
                    plan.get("id")?.as_str()?.to_string(),
                    plan.get("name")?.as_str()?.to_string(),
                ))
            })
            .collect::<std::collections::HashMap<_, _>>();
        for item in &mut items {
            if let Some(name) = item
                .get("planId")
                .and_then(Value::as_str)
                .and_then(|id| names.get(id))
            {
                if let Some(object) = item.as_object_mut() {
                    object.insert("planName".into(), Value::String(name.clone()));
                }
            }
        }
    }
    Ok(items)
}

#[tauri::command]
pub async fn get_execution_logs(
    execution_id: String,
    after_seq: Option<i64>,
    state: State<'_, AgentState>,
) -> Result<Value, String> {
    if execution_id.is_empty() || execution_id.len() > 26 {
        return Err("EXECUTION_ID_INVALID".into());
    }
    let creds = state
        .credentials
        .lock()
        .map_err(|_| "AGENT_STATE_UNAVAILABLE")?
        .clone()
        .ok_or("AGENT_NOT_BOUND")?;
    let response = Client::new()
        .get(format!(
            "{}/api/v1/executions/{execution_id}/logs",
            creds.base_url.trim_end_matches('/')
        ))
        .query(&[
            ("afterSeq", after_seq.unwrap_or(0).to_string()),
            ("limit", "500".to_string()),
        ])
        .send()
        .await
        .map_err(|_| "EXECUTION_LOGS_UNAVAILABLE")?;
    if !response.status().is_success() {
        return Err(format!(
            "EXECUTION_LOGS_HTTP_{}",
            response.status().as_u16()
        ));
    }
    response
        .json()
        .await
        .map_err(|_| "EXECUTION_LOGS_INVALID".into())
}

fn validate_center_url(value: &str) -> Result<String, String> {
    let normalized = value.trim().trim_end_matches('/');
    let parsed = reqwest::Url::parse(normalized).map_err(|_| "CENTER_URL_INVALID".to_string())?;
    if parsed.host_str().is_none() || !parsed.username().is_empty() || parsed.password().is_some() {
        return Err("CENTER_URL_INVALID".into());
    }
    let secure = parsed.scheme() == "https";
    let loopback = parsed.scheme() == "http"
        && matches!(parsed.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"));
    let remote_http = parsed.scheme() == "http";
    if secure || loopback || remote_http {
        Ok(normalized.to_string())
    } else {
        Err("CENTER_URL_INVALID".into())
    }
}

#[tauri::command]
pub async fn bind_agent(
    state: State<'_, AgentState>,
    base_url: String,
    name: String,
    code: String,
) -> Result<(), String> {
    let base_url = validate_center_url(&base_url)?;
    if name.trim().is_empty() || code.trim().is_empty() {
        return Err("AGENT_BIND_FIELDS_REQUIRED".into());
    }
    let _binding = state.begin_binding()?;
    let fingerprint = if state
        .credentials
        .lock()
        .map_err(|_| "AGENT_STATE_UNAVAILABLE")?
        .is_some()
    {
        agent::new_binding_fingerprint()
    } else {
        agent::fingerprint().map_err(|_| "MACHINE_FINGERPRINT_UNAVAILABLE".to_string())?
    };
    let response = Client::builder().timeout(std::time::Duration::from_secs(30)).build()
        .map_err(|_| "CENTER_API_UNAVAILABLE")?.post(format!("{base_url}/api/v1/agents/bind/complete"))
        .json(&json!({"code": code.trim(), "name": name.trim(), "fingerprint": fingerprint, "agentVersion": env!("CARGO_PKG_VERSION"), "capabilities": {"interactiveSession": true}, "browsers": {}}))
        .send().await.map_err(|_| "CENTER_API_UNAVAILABLE".to_string())?;
    if !response.status().is_success() {
        let status = response.status().as_u16();
        let body = response.json::<Value>().await.unwrap_or(Value::Null);
        return Err(body
            .get("code")
            .and_then(Value::as_str)
            .unwrap_or(&format!("AGENT_BIND_HTTP_{status}"))
            .to_string());
    }
    let body: serde_json::Value = response
        .json()
        .await
        .map_err(|_| "AGENT_BIND_RESPONSE_INVALID".to_string())?;
    let creds = Credentials {
        base_url,
        agent_id: body
            .get("agentId")
            .and_then(|v| v.as_str())
            .ok_or("AGENT_BIND_RESPONSE_INVALID")?
            .into(),
        token: body
            .get("token")
            .and_then(|v| v.as_str())
            .ok_or("AGENT_BIND_RESPONSE_INVALID")?
            .into(),
        name: body.get("name").and_then(Value::as_str).unwrap_or(name.trim()).into(),
        fingerprint,
    };
    state.replace_binding(creds, |value| {
        credentials::save(value).map_err(|_| "CREDENTIAL_STORE_UNAVAILABLE".to_string())
    })
}

#[cfg(test)]
mod tests {
    use super::{clean_cache_at, directory_size, validate_center_url};
    use std::fs;

    #[test]
    fn remote_http_is_accepted_by_default() {
        assert_eq!(
            validate_center_url("http://rpa-platform-api.tst.jianke.com").unwrap(),
            "http://rpa-platform-api.tst.jianke.com"
        );
    }

    #[test]
    fn https_and_loopback_http_remain_available() {
        assert_eq!(
            validate_center_url("https://rpa.example.com/").unwrap(),
            "https://rpa.example.com"
        );
        assert_eq!(
            validate_center_url("http://127.0.0.1:8000").unwrap(),
            "http://127.0.0.1:8000"
        );
    }

    #[test]
    fn cache_size_walks_files() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let nested = directory.path().join("packages/cache");
        fs::create_dir_all(&nested).expect("create cache tree");
        fs::write(nested.join("package.zip"), b"12345").expect("write fixture");
        assert_eq!(directory_size(directory.path()).expect("measure cache"), 5);
    }

    #[test]
    fn cache_cleanup_removes_cache_and_preserves_configuration() {
        let directory = tempfile::tempdir().expect("temporary directory");
        let cache = directory.path().join("packages/process-a");
        fs::create_dir_all(&cache).expect("create cache tree");
        fs::write(cache.join("package.zip"), b"12345").expect("write fixture");
        fs::create_dir_all(directory.path().join("config")).expect("create config");
        fs::write(directory.path().join("config/credentials.bin"), b"secret")
            .expect("write config");
        assert_eq!(clean_cache_at(directory.path()).expect("clean cache"), 5);
        assert!(!directory.path().join("packages").exists());
        assert!(directory.path().join("config/credentials.bin").exists());
    }
}

#[tauri::command]
pub fn set_receive_enabled(state: State<'_, AgentState>, enabled: bool) -> Result<(), String> {
    state
        .status
        .lock()
        .map_err(|_| "AGENT_STATE_UNAVAILABLE")?
        .receive_enabled = enabled;
    Ok(())
}

#[tauri::command]
pub fn set_autostart_enabled(state: State<'_, AgentState>, enabled: bool) -> Result<(), String> {
    #[cfg(windows)]
    {
        if enabled {
            windows_autostart::install()?;
        } else {
            windows_autostart::remove()?;
        }
    }
    #[cfg(not(windows))]
    {
        return Err("AUTOSTART_WINDOWS_ONLY".into());
    }
    state
        .status
        .lock()
        .map_err(|_| "AGENT_STATE_UNAVAILABLE")?
        .auto_start_enabled = enabled;
    Ok(())
}

pub fn autostart_enabled() -> bool {
    #[cfg(windows)]
    {
        return windows_autostart::is_enabled();
    }
    #[cfg(not(windows))]
    {
        false
    }
}

#[tauri::command]
pub fn open_logs_directory() -> Result<(), String> {
    let path = agent::data_dir().map_err(|e| e.to_string())?.join("logs");
    std::fs::create_dir_all(&path).map_err(|_| "LOG_DIRECTORY_UNAVAILABLE")?;
    #[cfg(windows)]
    std::process::Command::new("explorer")
        .arg(path)
        .spawn()
        .map_err(|_| "OPEN_DIRECTORY_FAILED")?;
    #[cfg(not(windows))]
    return Err("OPEN_DIRECTORY_WINDOWS_ONLY".into());
    Ok(())
}

#[tauri::command]
pub fn clean_idle_cache(state: State<'_, AgentState>) -> Result<u64, String> {
    let status = state.status.lock().map_err(|_| "AGENT_STATE_UNAVAILABLE")?;
    if status.current_execution.is_some() || status.execution_status != "IDLE" {
        return Err("CACHE_CLEAN_BUSY".into());
    }
    drop(status);
    let root = agent::data_dir().map_err(|_| "AGENT_USER_DATA_DIRECTORY_UNAVAILABLE")?;
    Ok(clean_cache_at(&root).map_err(|_| "CACHE_CLEAN_FAILED".to_string())?)
}

fn clean_cache_at(root: &std::path::Path) -> std::io::Result<u64> {
    let mut bytes = 0;
    for name in ["packages", "envs", "artifacts", "runtimes"] {
        let path = root.join(name);
        if path.exists() {
            bytes += directory_size(&path)?;
            std::fs::remove_dir_all(path)?;
        }
    }
    Ok(bytes)
}

fn directory_size(path: &std::path::Path) -> std::io::Result<u64> {
    let metadata = std::fs::symlink_metadata(path)?;
    if metadata.file_type().is_symlink() {
        return Ok(metadata.len());
    }
    if metadata.is_file() {
        return Ok(metadata.len());
    }
    let mut total = 0;
    for entry in std::fs::read_dir(path)? {
        total += directory_size(&entry?.path())?;
    }
    Ok(total)
}

#[tauri::command]
pub fn check_for_updates() -> Result<(), String> {
    Err("UPDATER_NOT_CONFIGURED".into())
}

#[tauri::command]
pub fn cancel_execution(_execution_id: String) -> Result<(), String> {
    Err("EXECUTION_SUPERVISOR_NOT_READY".into())
}

#[cfg(windows)]
mod windows_autostart {
    use winreg::{enums::HKEY_CURRENT_USER, RegKey};
    const RUN_KEY: &str = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    const VALUE: &str = "RpaAgent";

    pub fn install() -> Result<(), String> {
        let exe = std::env::current_exe().map_err(|_| "AGENT_EXE_PATH_UNAVAILABLE")?;
        let key = RegKey::predef(HKEY_CURRENT_USER)
            .create_subkey(RUN_KEY)
            .map_err(|_| "AUTOSTART_REGISTRY_FAILED")?
            .0;
        let value = format!("\"{}\" --watchdog", exe.display());
        key.set_value(VALUE, &value)
            .map_err(|_| "AUTOSTART_REGISTRY_FAILED")?;
        Ok(())
    }

    pub fn remove() -> Result<(), String> {
        if let Ok(key) = RegKey::predef(HKEY_CURRENT_USER)
            .open_subkey_with_flags(RUN_KEY, winreg::enums::KEY_SET_VALUE)
        {
            match key.delete_value(VALUE) {
                Ok(()) => {}
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
                Err(_) => return Err("AUTOSTART_REGISTRY_FAILED".into()),
            }
        }
        Ok(())
    }

    pub fn is_enabled() -> bool {
        let value = RegKey::predef(HKEY_CURRENT_USER)
            .open_subkey(RUN_KEY)
            .and_then(|key| key.get_value::<String, _>(VALUE))
            .ok();
        match value {
            Some(value) if value.trim_end().ends_with("--watchdog") => true,
            Some(_) => install().is_ok(),
            None => false,
        }
    }

    #[cfg(test)]
    mod tests {
        use super::{is_enabled, remove, RUN_KEY, VALUE};
        use winreg::{enums::HKEY_CURRENT_USER, RegKey};

        struct Restore(Option<String>);

        impl Drop for Restore {
            fn drop(&mut self) {
                if let Ok((key, _)) = RegKey::predef(HKEY_CURRENT_USER).create_subkey(RUN_KEY) {
                    if let Some(value) = &self.0 {
                        let _ = key.set_value(VALUE, value);
                    } else {
                        let _ = key.delete_value(VALUE);
                    }
                }
            }
        }

        #[test]
        fn current_user_autostart_round_trip() {
            let old_value = RegKey::predef(HKEY_CURRENT_USER)
                .open_subkey(RUN_KEY)
                .and_then(|key| key.get_value::<String, _>(VALUE))
                .ok();
            let _restore = Restore(old_value);
            let legacy = std::env::current_exe().expect("test executable path");
            let key = RegKey::predef(HKEY_CURRENT_USER)
                .create_subkey(RUN_KEY)
                .expect("open startup key")
                .0;
            key.set_value(VALUE, &legacy.to_string_lossy().to_string())
                .expect("write legacy startup value");
            assert!(is_enabled(), "legacy startup value should be migrated");
            let value = RegKey::predef(HKEY_CURRENT_USER)
                .open_subkey(RUN_KEY)
                .and_then(|key| key.get_value::<String, _>(VALUE))
                .expect("read startup value");
            assert!(value.ends_with("--watchdog"));
            assert!(is_enabled());
            remove().expect("remove current-user startup value");
            assert!(!is_enabled());
        }
    }
}
