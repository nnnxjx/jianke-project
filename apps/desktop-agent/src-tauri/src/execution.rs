use crate::{
    agent::{self, AgentState, AgentStatus},
    credentials::Credentials,
    spool::{LogSpool, SpoolLease},
};
use chrono::{SecondsFormat, Utc};
use reqwest::blocking::Client;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::{BufRead, BufReader, Read},
    path::{Component, Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Arc,
    },
    thread,
    time::{Duration, Instant},
};
use tauri::{AppHandle, Emitter, Manager};
use uuid::Uuid;
use zip::ZipArchive;

#[derive(Debug)]
struct Lease {
    token: String,
    generation: i64,
}

fn complete_claim_error(
    creds: &Credentials,
    execution_id: &str,
    lease: &Lease,
    code: &str,
    message: &str,
) {
    if execution_id.is_empty() || lease.token.is_empty() {
        return;
    }
    let _ = Client::new().post(format!("{}/api/v1/executions/{execution_id}/complete", creds.base_url.trim_end_matches('/')))
        .json(&json!({"agentId": creds.agent_id, "leaseToken": lease.token, "leaseGeneration": lease.generation, "status": "FAILED", "exitCode": -1, "output": null, "errorCode": code, "errorMessage": message.chars().take(2000).collect::<String>()}))
        .send();
}

struct Run {
    execution_id: String,
    process_name: String,
    version: String,
    python: String,
    entrypoint: String,
    code: String,
    artifact_url: String,
    artifact_hash: String,
    lock_hash: String,
    parameters: Value,
    input_files: Vec<Value>,
    browser: Value,
    result_enabled: bool,
    result_schema: Option<Value>,
    timeout_seconds: u64,
    lease: Lease,
}

pub fn claim_and_run(app: AppHandle, creds: Credentials) {
    let spool = match agent::data_dir().and_then(|root| {
        LogSpool::open(root.join("spool").join("agent.sqlite3")).map_err(anyhow::Error::msg)
    }) {
        Ok(spool) => spool,
        Err(error) => {
            update_status(&app, |status| status.last_error = Some(error.to_string()));
            return;
        }
    };
    replay_spool(&creds, &spool);
    let claimed = match claim(&creds) {
        Ok(Some(claim)) => claim,
        Ok(None) => {
            update_status(&app, |status| status.execution_status = "IDLE".into());
            return;
        }
        Err(error) => {
            update_status(&app, |status| {
                status.execution_status = "IDLE".into();
                status.last_error = Some(error);
            });
            return;
        }
    };
    let run = match parse_claim(&creds, claimed) {
        Ok(run) => run,
        Err((execution_id, lease, code, message)) => {
            complete_claim_error(&creds, &execution_id, &lease, &code, &message);
            update_status(&app, |status| {
                status.execution_status = "IDLE".into();
                status.current_execution = None;
                status.last_error = Some(code);
            });
            return;
        }
    };
    if let Err(code) = spool.register_lease(
        &run.execution_id,
        &creds.agent_id,
        &SpoolLease {
            token: run.lease.token.clone(),
            generation: run.lease.generation,
        },
    ) {
        complete_claim_error(&creds, &run.execution_id, &run.lease, &code, &code);
        update_status(&app, |status| {
            status.execution_status = "IDLE".into();
            status.current_execution = None;
            status.last_error = Some(code);
        });
        return;
    }
    update_status(&app, |status| {
        status.execution_status = "RUNNING".into();
        status.current_execution = Some(json!({
            "id": run.execution_id,
            "processName": run.process_name,
            "version": run.version,
            "startedAt": Utc::now().to_rfc3339_opts(SecondsFormat::Millis, true),
            "progress": 0
        }));
        status.last_error = None;
    });
    thread::spawn(move || {
        let cancel = Arc::new(AtomicBool::new(false));
        let lease_lost = Arc::new(AtomicBool::new(false));
        let stop = Arc::new(AtomicBool::new(false));
        spawn_lease_watchers(
            creds.clone(),
            run.execution_id.clone(),
            run.lease.token.clone(),
            run.lease.generation,
            Arc::clone(&cancel),
            Arc::clone(&lease_lost),
            Arc::clone(&stop),
        );
        let result = run_claimed(&app, &creds, run, cancel, lease_lost, Arc::clone(&stop));
        stop.store(true, Ordering::SeqCst);
        update_status(&app, |status| {
            status.execution_status = "IDLE".into();
            status.current_execution = None;
            status.last_error = result.err();
        });
    });
}

fn claim(creds: &Credentials) -> Result<Option<Value>, String> {
    let response = Client::new()
        .post(format!(
            "{}/api/v1/executions/claim",
            creds.base_url.trim_end_matches('/')
        ))
        .json(&json!({"agentId": creds.agent_id}))
        .send()
        .map_err(|_| "CLAIM_REQUEST_FAILED".to_string())?;
    if !response.status().is_success() {
        return Err(format!("CLAIM_HTTP_{}", response.status().as_u16()));
    }
    let body: Value = response
        .json()
        .map_err(|_| "CLAIM_RESPONSE_INVALID".to_string())?;
    if body.get("execution").is_none_or(Value::is_null) {
        Ok(None)
    } else {
        Ok(Some(body))
    }
}

fn parse_claim(creds: &Credentials, claim: Value) -> Result<Run, (String, Lease, String, String)> {
    let execution = claim.get("execution").cloned().unwrap_or(Value::Null);
    let execution_id = execution
        .get("id")
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_string();
    let lease_value = claim.get("lease").cloned().unwrap_or(Value::Null);
    let lease = Lease {
        token: lease_value
            .get("token")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_string(),
        generation: lease_value
            .get("generation")
            .and_then(Value::as_i64)
            .unwrap_or_default(),
    };
    let fail = |code: &str, message: &str| {
        (
            execution_id.clone(),
            Lease {
                token: lease.token.clone(),
                generation: lease.generation,
            },
            code.into(),
            message.into(),
        )
    };
    if execution_id.is_empty() || lease.token.is_empty() || lease.generation <= 0 {
        return Err(fail(
            "CLAIM_RESPONSE_INVALID",
            "execution lease is incomplete",
        ));
    }
    let manifest = claim.get("manifest").cloned().unwrap_or(Value::Null);
    let runtime = manifest.get("runtime").cloned().unwrap_or(Value::Null);
    let artifact = claim.get("artifact").cloned().unwrap_or(Value::Null);
    let get_string =
        |value: &Value, key: &str| value.get(key).and_then(Value::as_str).map(str::to_owned);
    let code = get_string(&manifest, "code");
    let version = get_string(&manifest, "version");
    let python = get_string(&runtime, "python");
    let entrypoint = get_string(&runtime, "entrypoint");
    let artifact_hash = get_string(&artifact, "sha256");
    let artifact_url = get_string(&artifact, "downloadUrl");
    let missing = code.is_none()
        || version.is_none()
        || python.is_none()
        || entrypoint.is_none()
        || artifact_hash.is_none()
        || artifact_url.is_none();
    if missing {
        return Err(fail(
            "CLAIM_MANIFEST_INCOMPLETE",
            "claim manifest or artifact metadata is incomplete",
        ));
    }
    let parameters = claim
        .get("parameters")
        .or_else(|| execution.get("inputSnapshot"))
        .cloned()
        .unwrap_or_else(|| json!({}));
    if !parameters.is_object() {
        return Err(fail(
            "CLAIM_PARAMETERS_INVALID",
            "claim parameters must be an object",
        ));
    }
    let artifact_hash = artifact_hash.unwrap();
    let lock_hash = get_string(&runtime, "lockHash").unwrap_or_else(|| artifact_hash.clone());
    let url = artifact_url.unwrap();
    let artifact_url = if url.starts_with("http://") || url.starts_with("https://") {
        url
    } else {
        format!(
            "{}{}",
            creds.base_url.trim_end_matches('/'),
            if url.starts_with('/') {
                url
            } else {
                format!("/{url}")
            }
        )
    };
    Ok(Run {
        execution_id,
        process_name: get_string(&manifest, "name")
            .or_else(|| code.clone())
            .unwrap_or_default(),
        version: version.unwrap(),
        python: python.unwrap(),
        entrypoint: entrypoint.unwrap(),
        code: code.unwrap(),
        artifact_url,
        artifact_hash,
        lock_hash,
        parameters,
        input_files: claim
            .get("inputFiles")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default(),
        browser: claim.get("browser").cloned().unwrap_or_else(|| json!({})),
        result_enabled: claim
            .get("resultEnabled")
            .and_then(Value::as_bool)
            .unwrap_or(false),
        result_schema: claim.get("resultSchema").cloned(),
        timeout_seconds: manifest
            .get("execution")
            .and_then(|execution| execution.get("timeoutSeconds"))
            .and_then(Value::as_u64)
            .unwrap_or(14_400),
        lease,
    })
}

fn managed_browser_spec(browser: &Value, center: &str) -> Result<Value, String> {
    if browser.get("managedProfile").and_then(Value::as_bool) != Some(true) {
        return Ok(browser.clone());
    }
    let id = browser.get("profileId").and_then(Value::as_str).unwrap_or("");
    let origin = browser.get("originType").and_then(Value::as_str).unwrap_or("");
    let kind = browser.get("browserType").and_then(Value::as_str).unwrap_or("");
    let valid_id = id.len() == 26 && id.bytes().all(|c| b"0123456789ABCDEFGHJKMNPQRSTVWXYZ".contains(&c));
    if !valid_id || origin.trim().is_empty() || origin.chars().count() > 128
        || !["chrome", "sincerely"].contains(&kind)
        || browser.get("generation").and_then(Value::as_u64).unwrap_or(0) == 0
        || browser.get("environmentRevision").and_then(Value::as_u64).unwrap_or(0) == 0
    {
        return Err("PROFILE_CONTEXT_INVALID".into());
    }
    let mut spec = browser.clone();
    let object = spec.as_object_mut().ok_or("PROFILE_CONTEXT_INVALID")?;
    object.remove("profileDir");
    object.remove("profileName");
    object.insert("serviceScope".into(), json!(center.trim_end_matches('/')));
    object.insert("keepOpen".into(), json!(false));
    object.insert("type".into(), json!(kind));
    Ok(spec)
}

struct EphemeralLoginFile(PathBuf);

impl Drop for EphemeralLoginFile {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

fn run_claimed(
    _app: &AppHandle,
    creds: &Credentials,
    run: Run,
    cancel: Arc<AtomicBool>,
    lease_lost: Arc<AtomicBool>,
    stop: Arc<AtomicBool>,
) -> Result<(), String> {
    let paths =
        agent::data_dir().map_err(|_| "AGENT_USER_DATA_DIRECTORY_UNAVAILABLE".to_string())?;
    let work = paths.join("work").join(&run.execution_id);
    fs::create_dir_all(&work).map_err(|_| "WORK_DIRECTORY_CREATE_FAILED".to_string())?;
    let client = Client::new();
    let spool = match agent::data_dir().and_then(|root| {
        LogSpool::open(root.join("spool").join("agent.sqlite3")).map_err(anyhow::Error::msg)
    }) {
        Ok(spool) => spool,
        Err(code) => return finish_failure(creds, &run, &code.to_string(), &code.to_string()),
    };
    platform_event(
        creds,
        &run,
        &spool,
        "execution.preparing",
        "Agent 开始准备流程包和运行环境",
        json!({}),
    );
    let package = paths.join("packages").join(&run.artifact_hash);
    if !package.join("requirements.lock").is_file() {
        let result = (|| -> Result<(), String> {
            let response = client
                .get(&run.artifact_url)
                .send()
                .map_err(|_| "ARTIFACT_DOWNLOAD_FAILED".to_string())?;
            if !response.status().is_success() {
                return Err(format!(
                    "ARTIFACT_DOWNLOAD_HTTP_{}",
                    response.status().as_u16()
                ));
            }
            let mut bytes = Vec::new();
            response
                .take(100 * 1024 * 1024 + 1)
                .read_to_end(&mut bytes)
                .map_err(|_| "ARTIFACT_DOWNLOAD_FAILED".to_string())?;
            if bytes.len() > 100 * 1024 * 1024 {
                return Err("ARTIFACT_SIZE_INVALID".into());
            }
            if hex(&Sha256::digest(&bytes)) != run.artifact_hash {
                return Err("ARTIFACT_SHA256_MISMATCH".into());
            }
            let staging = package.with_extension(format!("tmp-{}", Uuid::new_v4().simple()));
            if staging.exists() {
                fs::remove_dir_all(&staging).map_err(|_| "ARTIFACT_STAGING_CLEAN_FAILED")?;
            }
            fs::create_dir_all(&staging).map_err(|_| "ARTIFACT_STAGING_CREATE_FAILED")?;
            if let Err(error) = safe_extract(&bytes, &staging) {
                let _ = fs::remove_dir_all(&staging);
                return Err(error);
            }
            if !staging.join("requirements.lock").is_file() {
                let _ = fs::remove_dir_all(&staging);
                return Err("PACKAGE_LOCKFILE_MISSING".into());
            }
            if package.exists() {
                fs::remove_dir_all(&package).map_err(|_| "PACKAGE_CACHE_REPLACE_FAILED")?;
            }
            if let Some(parent) = package.parent() {
                fs::create_dir_all(parent).map_err(|_| "PACKAGE_CACHE_CREATE_FAILED")?;
            }
            fs::rename(staging, &package).map_err(|_| "PACKAGE_CACHE_COMMIT_FAILED")?;
            Ok(())
        })();
        if let Err(code) = result {
            return finish_failure(creds, &run, &code, &code);
        }
    }
    let entrypoint_relative = Path::new(&run.entrypoint);
    let entrypoint = package.join(entrypoint_relative);
    if entrypoint_relative
        .components()
        .any(|part| !matches!(part, Component::Normal(_)))
        || !entrypoint.starts_with(&package)
        || !entrypoint.is_file()
    {
        return finish_failure(
            creds,
            &run,
            "MANIFEST_ENTRYPOINT_INVALID",
            "manifest entrypoint is not a package file",
        );
    }
    platform_event(
        creds,
        &run,
        &spool,
        "package.ready",
        "流程包校验完成",
        json!({"sha256": run.artifact_hash}),
    );
    let uv = locate_uv().ok_or_else(|| "UV_NOT_FOUND".to_string());
    let uv = match uv {
        Ok(path) => path,
        Err(code) => return finish_failure(creds, &run, &code, &code),
    };
    let env_hash = hex(&Sha256::digest(
        format!(
            "{}:{}:{}:{}",
            run.code, run.version, run.python, run.lock_hash
        )
        .as_bytes(),
    ));
    let env_dir = paths.join("envs").join(env_hash);
    let venv = env_dir.join("venv");
    let python = venv.join("Scripts").join("python.exe");
    let state_file = env_dir.join("environment.json");
    let is_ready = state_file.is_file()
        && python.is_file()
        && fs::read_to_string(&state_file).ok().is_some_and(|s| {
            s == format!("{}:{}:{}", run.python, run.lock_hash, run.artifact_hash)
        });
    if !is_ready {
        platform_event(
            creds,
            &run,
            &spool,
            "environment.preparing",
            "开始准备 Python 运行环境",
            json!({"python": run.python}),
        );
        let _ = fs::remove_dir_all(&venv);
        if fs::create_dir_all(&env_dir).is_err() {
            return finish_failure(
                creds,
                &run,
                "ENVIRONMENT_CREATE_FAILED",
                "cannot create environment directory",
            );
        }
        let venv_args = create_venv_args(&run.python, &venv);
        let created = run_uv_command(
            &uv,
            venv_args.iter().map(String::as_str),
            &venv,
            &package,
            creds,
            &run,
            &spool,
            "environment.uv_venv",
        );
        if !created {
            return finish_failure(
                creds,
                &run,
                "PYTHON_ENVIRONMENT_CREATE_FAILED",
                "uv failed to create the workflow environment",
            );
        }
        let index = match configured_pypi_index() {
            Ok(index) => index,
            Err(code) => return finish_failure(creds, &run, &code, &code),
        };
        let python_arg = python.to_string_lossy().into_owned();
        let lock_arg = package.join("requirements.lock");
        let sync_args = [
            "pip".to_string(),
            "sync".into(),
            "--default-index".into(),
            index.clone(),
            "--allow-empty-requirements".into(),
            "--python".into(),
            python_arg,
            lock_arg.to_string_lossy().into_owned(),
        ];
        let sync = run_uv_command(
            &uv,
            sync_args.iter().map(String::as_str),
            &venv,
            &package,
            creds,
            &run,
            &spool,
            "environment.uv_sync",
        );
        if !sync {
            return finish_failure(
                creds,
                &run,
                "PYTHON_DEPENDENCIES_INSTALL_FAILED",
                "uv failed to install workflow dependencies",
            );
        }
        if fs::write(
            &state_file,
            format!("{}:{}:{}", run.python, run.lock_hash, run.artifact_hash),
        )
        .is_err()
        {
            return finish_failure(
                creds,
                &run,
                "ENVIRONMENT_STATE_WRITE_FAILED",
                "cannot persist environment state",
            );
        }
    }
    platform_event(
        creds,
        &run,
        &spool,
        "environment.ready",
        "Python 运行环境已就绪",
        json!({"reused": is_ready}),
    );
    let parameters = match materialize_inputs(&client, creds, &run, &work) {
        Ok(value) => value,
        Err(code) => return finish_failure(creds, &run, &code, &code),
    };
    if cancel.load(Ordering::SeqCst) {
        return finish(
            creds,
            &run,
            json!({"status": "CANCELLED", "exitCode": -1, "output": null, "errorCode": null}),
        );
    }
    if lease_lost.load(Ordering::SeqCst) {
        return finish_failure(
            creds,
            &run,
            "LEASE_RENEW_FAILED",
            "execution lease renewal failed during preparation",
        );
    }
    let input_path = work.join("input.json");
    let output_path = work.join("output.json");
    if fs::write(
        &input_path,
        serde_json::to_vec_pretty(&parameters).unwrap_or_default(),
    )
    .is_err()
    {
        return finish_failure(
            creds,
            &run,
            "INPUT_SNAPSHOT_WRITE_FAILED",
            "cannot write process input",
        );
    }
    platform_event(
        creds,
        &run,
        &spool,
        "input.ready",
        "流程输入已准备",
        json!({"inputFileCount": run.input_files.len()}),
    );
    let mut environment = std::env::vars().collect::<std::collections::HashMap<_, _>>();
    environment.insert(
        "RPA_INPUT_FILE".into(),
        input_path.to_string_lossy().into_owned(),
    );
    environment.insert(
        "RPA_OUTPUT_FILE".into(),
        output_path.to_string_lossy().into_owned(),
    );
    environment.insert("RPA_EXECUTION_ID".into(), run.execution_id.clone());
    environment.insert("RPA_EXECUTION_SOURCE".into(), "platform".into());
    environment.insert("RPA_CENTER_URL".into(), creds.base_url.trim_end_matches('/').into());
    environment.insert("PYTHONUNBUFFERED".into(), "1".into());
    environment.insert("PYTHONUTF8".into(), "1".into());
    environment.insert("PYTHONIOENCODING".into(), "utf-8".into());
    if run.browser.is_object() && !run.browser.as_object().unwrap().is_empty() {
        let trusted_browser = match managed_browser_spec(&run.browser, &creds.base_url) {
            Ok(spec) => spec,
            Err(code) => return finish_failure(creds, &run, &code, &code),
        };
        if let Ok(spec) = serde_json::to_vec(&trusted_browser) {
            let browser_path = work.join("browser.json");
            if fs::write(&browser_path, spec).is_err() {
                return finish_failure(creds, &run, "BROWSER_SPEC_WRITE_FAILED", "cannot write browser context");
            }
            environment.insert(
                "RPA_BROWSER_SPEC_FILE".into(),
                browser_path.to_string_lossy().into_owned(),
            );
        }
    }
    let login_path = work.join("shop-login.json");
    let _login_cleanup = EphemeralLoginFile(login_path.clone());
    if run.browser.get("managedProfile").and_then(Value::as_bool) == Some(true) {
        let response = client.post(format!("{}/api/v1/executions/{}/shop-login-context", creds.base_url.trim_end_matches('/'), run.execution_id))
            .json(&json!({"agentId":creds.agent_id,"leaseToken":run.lease.token,"leaseGeneration":run.lease.generation})).send();
        let context = match response {
            Ok(response) if response.status().is_success() => response.json::<Value>().ok(),
            _ => None,
        };
        let Some(context) = context else {
            return finish_failure(creds, &run, "SHOP_LOGIN_CONTEXT_UNAVAILABLE", "cannot obtain shop login context");
        };
        if context.get("configured").and_then(Value::as_bool) == Some(true) {
            if context.get("originType") != run.browser.get("originType") {
                return finish_failure(creds, &run, "SHOP_LOGIN_CONTEXT_INVALID", "shop login identity mismatch");
            }
            if fs::write(&login_path, serde_json::to_vec(&context).unwrap_or_default()).is_err() {
                return finish_failure(creds, &run, "SHOP_LOGIN_CONTEXT_WRITE_FAILED", "cannot write shop login context");
            }
            environment.insert("RPA_SHOP_LOGIN_FILE".into(), login_path.to_string_lossy().into_owned());
        }
    }
    let mut command = Command::new(&python);
    command
        .arg("-u")
        .arg(entrypoint)
        .current_dir(&work)
        .env_clear()
        .envs(environment)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let mut child = match command.spawn() {
        Ok(child) => child,
        Err(_) => {
            let _ = fs::remove_file(&login_path);
            return finish_failure(
                creds,
                &run,
                "PROCESS_START_FAILED",
                "failed to start workflow Python process",
            )
        }
    };
    platform_event(
        creds,
        &run,
        &spool,
        "process.started",
        "流程 Python 子进程已启动",
        json!({"processId": child.id()}),
    );
    #[cfg(windows)]
    let process_job = match WindowsProcessJob::attach(&child) {
        Ok(job) => Some(job),
        Err(_) => {
            let _ = child.kill();
            let _ = child.wait();
            return finish_failure(
                creds,
                &run,
                "PROCESS_JOB_ATTACH_FAILED",
                "could not attach workflow to Windows Job Object",
            );
        }
    };
    #[cfg(not(windows))]
    let process_job: Option<NoopProcessJob> = None;
    report_status(creds, &run, "RUNNING");
    let (tx, rx) = mpsc::channel::<(String, String)>();
    spawn_reader(child.stdout.take(), "stdout", tx.clone());
    spawn_reader(child.stderr.take(), "stderr", tx.clone());
    drop(tx);
    let mut logs = Vec::new();
    let mut next_flush = Instant::now() + Duration::from_millis(500);
    let started_at = Instant::now();
    let mut exit_code = None;
    let mut ended_streams = 0;
    let mut timed_out = false;
    let mut spool_error = None;
    let mut delivery_error = None;
    loop {
        while let Ok((stream, line)) = rx.try_recv() {
            if line == "\0" {
                ended_streams += 1;
            } else {
                append_output_line(&mut logs, &stream, &line);
            }
        }
        if logs.len() >= 25 || Instant::now() >= next_flush {
            match send_logs(creds, &run, &spool, &logs) {
                Err(LogSendError::Spool(error)) => {
                    spool_error = Some(error);
                    terminate_process_tree(&mut child, process_job.as_ref());
                }
                Err(LogSendError::Delivery(error)) => delivery_error = Some(error),
                Ok(()) => delivery_error = None,
            }
            logs.clear();
            next_flush = Instant::now() + Duration::from_millis(500);
        }
        if started_at.elapsed() >= Duration::from_secs(run.timeout_seconds) && !timed_out {
            timed_out = true;
            terminate_process_tree(&mut child, process_job.as_ref());
        }
        if cancel.load(Ordering::SeqCst) || lease_lost.load(Ordering::SeqCst) {
            terminate_process_tree(&mut child, process_job.as_ref());
        }
        match child.try_wait() {
            Ok(Some(status)) => {
                exit_code = Some(status.code().unwrap_or(-1));
            }
            Ok(None) => {}
            Err(_) => {
                terminate_process_tree(&mut child, process_job.as_ref());
                exit_code = Some(-1);
            }
        }
        if exit_code.is_some() {
            while let Ok((stream, line)) = rx.try_recv() {
                if line == "\0" {
                    ended_streams += 1;
                } else {
                    append_output_line(&mut logs, &stream, &line);
                }
            }
            if ended_streams >= 2 {
                break;
            }
        }
        thread::sleep(Duration::from_millis(100));
    }
    stop.store(true, Ordering::SeqCst);
    let code = exit_code.unwrap_or(-1);
    match send_logs(creds, &run, &spool, &logs) {
        Err(LogSendError::Spool(error)) => spool_error = Some(error),
        Err(LogSendError::Delivery(error)) => delivery_error = Some(error),
        Ok(()) => delivery_error = None,
    }
    if code != 0 {
        platform_event(
            creds,
            &run,
            &spool,
            "process.exited_failed",
            "流程子进程以非零退出码结束",
            json!({"exitCode": code}),
        );
    }
    let _ = fs::remove_file(&login_path);
    let (status, error_code, output) = if lease_lost.load(Ordering::SeqCst) {
        ("FAILED", Some("LEASE_RENEW_FAILED"), None)
    } else if cancel.load(Ordering::SeqCst) {
        ("CANCELLED", None, None)
    } else if timed_out {
        ("FAILED", Some("PROCESS_TIMEOUT"), None)
    } else if spool_error.is_some() {
        ("FAILED", spool_error.as_deref(), None)
    } else {
        let output = if run.result_enabled {
            match fs::read(&output_path)
                .ok()
                .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
            {
                Some(value) if validate_schema(&value, run.result_schema.as_ref()) => Some(value),
                Some(_) => {
                    return finish_failure(
                        creds,
                        &run,
                        "RESULT_SCHEMA_INVALID",
                        "output.json did not match the result schema",
                    )
                }
                None if code == 0 => {
                    return finish_failure(
                        creds,
                        &run,
                        "OUTPUT_FILE_MISSING",
                        "result collection is enabled but output.json is missing",
                    )
                }
                None => None,
            }
        } else {
            None
        };
        if code == 0 {
            ("SUCCEEDED", None, output)
        } else {
            ("FAILED", Some("PROCESS_EXIT_NONZERO"), output)
        }
    };
    let result = finish(
        creds,
        &run,
        json!({
            "status": status,
            "exitCode": code,
            "output": output,
            "errorCode": error_code,
            "errorMessage": match error_code {
                Some("PROCESS_EXIT_NONZERO") => Some(format!("流程子进程退出码：{code}")),
                Some("PROCESS_TIMEOUT") => Some(format!("流程运行超过 {} 秒超时限制", run.timeout_seconds)),
                Some("LEASE_RENEW_FAILED") => Some("Agent 续租失败，已终止执行进程树".to_string()),
                Some(other) => Some(other.to_string()),
                None => None,
            },
        }),
    );
    if result.is_ok() {
        if let Some(error) = delivery_error {
            return Err(format!("LOG_UPLOAD_PENDING: {error}"));
        }
    }
    result
}

fn locate_uv() -> Option<PathBuf> {
    if let Some(path) = std::env::var_os("RPA_AGENT_UV") {
        let path = PathBuf::from(path);
        if path.is_file() {
            return Some(path);
        }
    }
    let name = if cfg!(windows) { "uv.exe" } else { "uv" };
    std::env::split_paths(&std::env::var_os("PATH")?)
        .map(|directory| directory.join(name))
        .find(|path| path.is_file())
}

fn create_venv_args(python_version: &str, venv: &Path) -> Vec<String> {
    vec![
        "venv".into(),
        "--python".into(),
        python_version.into(),
        venv.to_string_lossy().into_owned(),
    ]
}

const DEFAULT_PYPI_INDEX: &str = "https://pypi.tuna.tsinghua.edu.cn/simple";

fn normalize_pypi_index(value: &str) -> Result<String, String> {
    let url =
        reqwest::Url::parse(value.trim()).map_err(|_| "PYPI_INDEX_URL_INVALID".to_string())?;
    if !matches!(url.scheme(), "http" | "https")
        || url.host_str().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return Err("PYPI_INDEX_URL_INVALID".into());
    }
    Ok(value.trim().trim_end_matches('/').to_string())
}

fn configured_pypi_index() -> Result<String, String> {
    pypi_index_from(std::env::var("RPA_PYPI_INDEX_URL").ok().as_deref())
}

fn pypi_index_from(override_url: Option<&str>) -> Result<String, String> {
    normalize_pypi_index(override_url.unwrap_or(DEFAULT_PYPI_INDEX))
}

fn decode_process_line(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes)
        .trim_end_matches(['\r', '\n'])
        .to_string()
}

fn run_uv_command<'a>(
    uv: &Path,
    args: impl IntoIterator<Item = &'a str>,
    python: &Path,
    cwd: &Path,
    creds: &Credentials,
    run: &Run,
    spool: &LogSpool,
    event: &str,
) -> bool {
    platform_event(
        creds,
        run,
        spool,
        event,
        uv_progress_message(event),
        json!({"pythonEnvironment": python.to_string_lossy()}),
    );
    let output = Command::new(uv).args(args).current_dir(cwd).output();
    let Ok(output) = output else {
        platform_event(
            creds,
            run,
            spool,
            event,
            "uv 启动失败",
            json!({"errorCode": "UV_START_FAILED"}),
        );
        return false;
    };
    let stderr_tail = output_last_line(&output.stderr);
    let succeeded = output.status.success();
    let mut fields = json!({"pythonEnvironment": python.to_string_lossy()});
    if !succeeded {
        fields["exitCode"] = json!(output.status.code());
    }
    if !succeeded {
        if let Some(tail) = stderr_tail {
            fields["stderrTail"] = Value::String(tail);
        }
    }
    platform_event(
        creds,
        run,
        spool,
        event,
        uv_result_message(event, succeeded),
        fields,
    );
    succeeded
}

fn uv_progress_message(event: &str) -> &'static str {
    match event {
        "environment.uv_sync" => "正在安装流程依赖",
        "environment.uv_venv" => "正在创建 Python 虚拟环境",
        _ => "正在准备流程运行环境",
    }
}

fn uv_result_message(event: &str, succeeded: bool) -> &'static str {
    match (event, succeeded) {
        ("environment.uv_sync", true) => "流程依赖安装完成",
        ("environment.uv_sync", false) => "流程依赖安装失败",
        ("environment.uv_venv", true) => "Python 虚拟环境创建完成",
        ("environment.uv_venv", false) => "Python 虚拟环境创建失败",
        (_, true) => "流程运行环境准备完成",
        (_, false) => "流程运行环境准备失败",
    }
}

fn output_last_line(bytes: &[u8]) -> Option<String> {
    bytes
        .split(|byte| *byte == b'\n')
        .rev()
        .map(|line| String::from_utf8_lossy(line).trim().to_string())
        .find(|line| !line.is_empty())
        .map(|line| line.chars().take(2000).collect())
}

fn safe_extract(bytes: &[u8], destination: &Path) -> Result<(), String> {
    let mut archive = ZipArchive::new(std::io::Cursor::new(bytes))
        .map_err(|_| "PACKAGE_ZIP_INVALID".to_string())?;
    for index in 0..archive.len() {
        let mut item = archive
            .by_index(index)
            .map_err(|_| "PACKAGE_ZIP_INVALID".to_string())?;
        let name = item.name().replace('\\', "/");
        let path = Path::new(&name);
        if path
            .components()
            .any(|part| !matches!(part, Component::Normal(_)))
            || item
                .unix_mode()
                .is_some_and(|mode| mode & 0o170000 == 0o120000)
        {
            return Err("PACKAGE_PATH_INVALID".into());
        }
        let target = destination.join(path);
        if item.is_dir() {
            fs::create_dir_all(&target).map_err(|_| "PACKAGE_EXTRACT_FAILED".to_string())?;
            continue;
        }
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent).map_err(|_| "PACKAGE_EXTRACT_FAILED".to_string())?;
        }
        let mut output =
            fs::File::create(&target).map_err(|_| "PACKAGE_EXTRACT_FAILED".to_string())?;
        std::io::copy(&mut item, &mut output).map_err(|_| "PACKAGE_EXTRACT_FAILED".to_string())?;
    }
    Ok(())
}

fn materialize_inputs(
    client: &Client,
    creds: &Credentials,
    run: &Run,
    work: &Path,
) -> Result<Value, String> {
    let mut params = run
        .parameters
        .as_object()
        .cloned()
        .ok_or("CLAIM_PARAMETERS_INVALID")?;
    let files = run
        .input_files
        .iter()
        .filter_map(|item| {
            item.get("parameterName")
                .and_then(Value::as_str)
                .map(|name| (name.to_owned(), item))
        })
        .collect::<std::collections::HashMap<_, _>>();
    for (name, value) in params.clone() {
        let Some(reference) = value
            .as_str()
            .filter(|value| value.starts_with("rpa-file://"))
        else {
            continue;
        };
        let item = files.get(&name).ok_or("INPUT_FILE_METADATA_INVALID")?;
        let file_id = item
            .get("fileId")
            .and_then(Value::as_str)
            .ok_or("INPUT_FILE_METADATA_INVALID")?;
        if reference != format!("rpa-file://{file_id}") {
            return Err("INPUT_FILE_METADATA_INVALID".into());
        }
        let filename = item
            .get("fileName")
            .and_then(Value::as_str)
            .ok_or("INPUT_FILE_METADATA_INVALID")?;
        let ext = Path::new(filename)
            .extension()
            .and_then(|v| v.to_str())
            .map(|v| v.to_ascii_lowercase())
            .ok_or("INPUT_FILE_METADATA_INVALID")?;
        if !["xlsx", "xls"].contains(&ext.as_str()) {
            return Err("INPUT_FILE_METADATA_INVALID".into());
        }
        let url = format!(
            "{}/api/v1/executions/{}/input-files/{}/download",
            creds.base_url.trim_end_matches('/'),
            run.execution_id,
            file_id
        );
        let response = client.post(url).json(&json!({"agentId": creds.agent_id, "leaseToken": run.lease.token, "leaseGeneration": run.lease.generation})).send().map_err(|_| "INPUT_FILE_DOWNLOAD_FAILED".to_string())?;
        if !response.status().is_success() {
            return Err("INPUT_FILE_DOWNLOAD_FAILED".into());
        }
        let bytes = response
            .bytes()
            .map_err(|_| "INPUT_FILE_DOWNLOAD_FAILED".to_string())?;
        let size = item
            .get("sizeBytes")
            .and_then(Value::as_u64)
            .ok_or("INPUT_FILE_METADATA_INVALID")?;
        let expected_hash = item
            .get("sha256")
            .and_then(Value::as_str)
            .ok_or("INPUT_FILE_METADATA_INVALID")?;
        if bytes.len() as u64 != size || hex(&Sha256::digest(&bytes)) != expected_hash {
            return Err("INPUT_FILE_HASH_MISMATCH".into());
        }
        let directory = work.join("input-files");
        fs::create_dir_all(&directory).map_err(|_| "INPUT_FILE_WRITE_FAILED".to_string())?;
        let path = directory.join(format!("{}.{}", file_id, ext));
        let temp = path.with_extension(format!("{ext}.part"));
        fs::write(&temp, &bytes).map_err(|_| "INPUT_FILE_WRITE_FAILED".to_string())?;
        fs::rename(temp, &path).map_err(|_| "INPUT_FILE_WRITE_FAILED".to_string())?;
        params.insert(name, Value::String(path.to_string_lossy().into_owned()));
    }
    Ok(Value::Object(params))
}

fn spawn_reader(
    stream: Option<impl Read + Send + 'static>,
    channel: &str,
    tx: mpsc::Sender<(String, String)>,
) {
    if let Some(stream) = stream {
        let channel = channel.to_owned();
        thread::spawn(move || {
            let mut reader = BufReader::new(stream);
            let mut bytes = Vec::new();
            loop {
                bytes.clear();
                match reader.read_until(b'\n', &mut bytes) {
                    Ok(0) => break,
                    Ok(_) => {
                        let line = decode_process_line(&bytes);
                        let _ = tx.send((channel.clone(), line));
                    }
                    Err(_) => break,
                }
            }
            let _ = tx.send((channel, "\0".into()));
        });
    }
}

fn log_entry(channel: &str, line: &str) -> Value {
    json!({"eventId": Uuid::new_v4().simple().to_string(), "eventTime": Utc::now().to_rfc3339_opts(SecondsFormat::Millis, true), "logSource": "PROCESS", "level": "INFO", "event": channel, "message": line.chars().take(16000).collect::<String>()})
}

fn append_output_line(logs: &mut Vec<Value>, channel: &str, line: &str) {
    if !is_structured_log(line) {
        if let Some(last) = logs.last_mut().filter(|entry| entry["event"] == channel && entry["message"].as_str().unwrap_or("").chars().count() + line.chars().count() + 1 < 16000) {
            let message = last["message"].as_str().unwrap_or("").to_owned();
            last["message"] = format!("{message}\n{line}").into();
            return;
        }
    }
    logs.push(log_entry(channel, line));
}

fn is_structured_log(line: &str) -> bool {
    serde_json::from_str::<Value>(line).ok().is_some_and(|value| {
        value.get("event").and_then(Value::as_str).is_some()
            && value.get("message").and_then(Value::as_str).is_some()
    })
}

#[derive(Debug)]
enum LogSendError {
    Spool(String),
    Delivery(String),
}

const MAX_LOG_BATCH_BYTES: usize = 512 * 1024;
const MAX_LOG_BATCH_ENTRIES: usize = 100;

fn log_batch(entries: &[Value]) -> Result<Vec<Value>, String> {
    let mut batch = Vec::new();
    let mut size = 2;
    for entry in entries {
        let entry_size = serde_json::to_vec(entry)
            .map_err(|_| "LOG_UPLOAD_SERIALIZE_FAILED")?
            .len();
        let next_size = size + entry_size + usize::from(!batch.is_empty());
        if batch.len() == MAX_LOG_BATCH_ENTRIES || next_size > MAX_LOG_BATCH_BYTES {
            break;
        }
        batch.push(entry.clone());
        size = next_size;
    }
    if batch.is_empty() && !entries.is_empty() {
        return Err("LOG_UPLOAD_ENTRY_TOO_LARGE".into());
    }
    Ok(batch)
}

fn log_upload_http_error(status: reqwest::StatusCode, body: &str) -> String {
    let code = serde_json::from_str::<Value>(body)
        .ok()
        .and_then(|value| value.get("code")?.as_str().map(str::to_owned));
    match code {
        Some(code) => format!("LOG_UPLOAD_HTTP_{}:{code}", status.as_u16()),
        None => format!("LOG_UPLOAD_HTTP_{}", status.as_u16()),
    }
}

fn send_logs(
    creds: &Credentials,
    run: &Run,
    spool: &LogSpool,
    entries: &[Value],
) -> Result<(), LogSendError> {
    for entry in entries {
        spool
            .append(&run.execution_id, entry)
            .map_err(LogSendError::Spool)?;
    }
    flush_execution_logs(
        creds,
        spool,
        &run.execution_id,
        &creds.agent_id,
        &run.lease.token,
        run.lease.generation,
    )
    .map_err(LogSendError::Delivery)?;
    Ok(())
}

fn platform_event(
    creds: &Credentials,
    run: &Run,
    spool: &LogSpool,
    event: &str,
    message: &str,
    fields: Value,
) {
    let entry = json!({
        "eventId": Uuid::new_v4().simple().to_string(),
        "eventTime": Utc::now().to_rfc3339_opts(SecondsFormat::Millis, true),
        "logSource": "PLATFORM",
        "level": "INFO",
        "event": event,
        "message": message,
        "fields": fields,
    });
    let _ = send_logs(creds, run, spool, &[entry]);
}

fn flush_execution_logs(
    creds: &Credentials,
    spool: &LogSpool,
    execution_id: &str,
    agent_id: &str,
    token: &str,
    generation: i64,
) -> Result<(), String> {
    loop {
        let pending = match spool.pending_logs(execution_id, MAX_LOG_BATCH_ENTRIES) {
            Ok(entries) if !entries.is_empty() => entries,
            Ok(_) => return Ok(()),
            Err(error) => return Err(error),
        };
        let entries = log_batch(&pending)?;
        let response = match Client::new().post(format!("{}/api/v1/executions/{execution_id}/logs:batch", creds.base_url.trim_end_matches('/')))
            .json(&json!({"agentId": agent_id, "leaseToken": token, "leaseGeneration": generation, "entries": entries})).send() {
            Ok(response) if response.status().is_success() => response,
            Ok(response) => {
                let status = response.status();
                let body = response.text().unwrap_or_default();
                return Err(log_upload_http_error(status, &body));
            }
            Err(error) if error.is_timeout() => return Err("LOG_UPLOAD_TIMEOUT".into()),
            Err(error) if error.is_connect() => return Err("LOG_UPLOAD_CONNECT_FAILED".into()),
            Err(_) => return Err("LOG_UPLOAD_REQUEST_FAILED".into()),
        };
        let ack = response
            .json::<Value>()
            .map_err(|_| "LOG_UPLOAD_RESPONSE_INVALID")?
            .get("acknowledgedEventIds")
            .and_then(Value::as_array)
            .cloned()
            .ok_or("LOG_UPLOAD_ACK_MISSING")?;
        let ids = ack
            .iter()
            .filter_map(Value::as_str)
            .map(str::to_string)
            .collect::<Vec<_>>();
        if ids.is_empty() {
            return Err("LOG_UPLOAD_ACK_EMPTY".into());
        }
        let sent_ids = entries
            .iter()
            .filter_map(|entry| entry.get("eventId").and_then(Value::as_str))
            .collect::<std::collections::HashSet<_>>();
        if ids.iter().any(|id| !sent_ids.contains(id.as_str())) {
            return Err("LOG_UPLOAD_ACK_INVALID".into());
        }
        spool.acknowledge_logs(execution_id, &ids)?;
    }
}

pub fn replay_spool(creds: &Credentials, spool: &LogSpool) {
    if let Ok(batches) = spool.pending_log_batches() {
        for batch in batches {
            let _ = flush_execution_logs(
                creds,
                spool,
                &batch.execution_id,
                &batch.agent_id,
                &batch.lease.token,
                batch.lease.generation,
            );
        }
    }
    if let Ok(completions) = spool.pending_completions() {
        for item in completions {
            let response = Client::new().post(format!("{}/api/v1/executions/{}/complete", creds.base_url.trim_end_matches('/'), item.execution_id))
                .json(&json!({"agentId": item.agent_id, "leaseToken": item.lease.token, "leaseGeneration": item.lease.generation, "exitCode": item.payload.get("exitCode").and_then(Value::as_i64).unwrap_or(-1), "status": item.payload.get("status").and_then(Value::as_str).unwrap_or("FAILED"), "output": item.payload.get("output").cloned().unwrap_or(Value::Null), "errorCode": item.payload.get("errorCode").cloned().unwrap_or(Value::Null), "errorMessage": item.payload.get("errorMessage").cloned().unwrap_or(Value::Null)})).send();
            if response.is_ok_and(|response| response.status().is_success()) {
                let _ = spool.acknowledge_completion(&item.execution_id);
            }
        }
    }
}

fn spawn_lease_watchers(
    creds: Credentials,
    execution_id: String,
    token: String,
    generation: i64,
    cancelled: Arc<AtomicBool>,
    lease_lost: Arc<AtomicBool>,
    stop: Arc<AtomicBool>,
) {
    let renewal_creds = creds.clone();
    let renewal_id = execution_id.clone();
    let renewal_token = token.clone();
    let renewal_stop = Arc::clone(&stop);
    let renewal_lost = Arc::clone(&lease_lost);
    thread::spawn(move || {
        let client = Client::new();
        while !renewal_stop.load(Ordering::SeqCst) {
            thread::sleep(Duration::from_secs(20));
            if renewal_stop.load(Ordering::SeqCst) {
                break;
            }
            let result = client.post(format!("{}/api/v1/executions/{}/lease/renew", renewal_creds.base_url.trim_end_matches('/'), renewal_id))
                .json(&json!({"agentId": renewal_creds.agent_id, "leaseToken": renewal_token, "leaseGeneration": generation})).send();
            if !result.is_ok_and(|response| response.status().is_success()) {
                renewal_lost.store(true, Ordering::SeqCst);
                break;
            }
        }
    });
    let cancel_creds = creds;
    let cancel_stop = Arc::clone(&stop);
    thread::spawn(move || {
        let client = Client::new();
        while !cancel_stop.load(Ordering::SeqCst) {
            thread::sleep(Duration::from_secs(5));
            if cancel_stop.load(Ordering::SeqCst) {
                break;
            }
            let response = client
                .get(format!(
                    "{}/api/v1/executions/{}",
                    cancel_creds.base_url.trim_end_matches('/'),
                    execution_id
                ))
                .send();
            if response.is_ok_and(|response| {
                response
                    .json::<Value>()
                    .ok()
                    .and_then(|body| body.get("cancelRequested").and_then(Value::as_bool))
                    .unwrap_or(false)
            }) {
                cancelled.store(true, Ordering::SeqCst);
                break;
            }
        }
    });
}

fn terminate_process_tree<J: ProcessTreeJob>(child: &mut Child, job: Option<&J>) {
    if let Some(job) = job {
        job.terminate();
    }
    #[cfg(windows)]
    {
        let _ = Command::new("taskkill.exe")
            .args(["/PID", &child.id().to_string(), "/T", "/F"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
    let _ = child.kill();
}

trait ProcessTreeJob {
    fn terminate(&self);
}

#[cfg(windows)]
struct WindowsProcessJob(windows_sys::Win32::Foundation::HANDLE);

#[cfg(windows)]
impl WindowsProcessJob {
    fn attach(child: &Child) -> Result<Self, String> {
        use std::{
            mem::{size_of, zeroed},
            os::windows::io::AsRawHandle,
        };
        use windows_sys::Win32::{
            Foundation::{CloseHandle, HANDLE},
            System::JobObjects::{
                AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
                SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
            },
        };
        unsafe {
            let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if handle.is_null() {
                return Err("JOB_OBJECT_CREATE_FAILED".into());
            }
            let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let configured = SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &limits as *const _ as *const _,
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            let assigned = configured != 0
                && AssignProcessToJobObject(handle, child.as_raw_handle() as HANDLE) != 0;
            if !assigned {
                CloseHandle(handle);
                return Err("JOB_OBJECT_ASSIGN_FAILED".into());
            }
            Ok(Self(handle))
        }
    }
}

#[cfg(windows)]
impl ProcessTreeJob for WindowsProcessJob {
    fn terminate(&self) {
        unsafe {
            windows_sys::Win32::System::JobObjects::TerminateJobObject(self.0, 1);
        }
    }
}

#[cfg(windows)]
impl Drop for WindowsProcessJob {
    fn drop(&mut self) {
        unsafe {
            windows_sys::Win32::Foundation::CloseHandle(self.0);
        }
    }
}

#[cfg(all(test, windows))]
mod job_object_tests {
    use super::{ProcessTreeJob, WindowsProcessJob};
    use std::{
        process::{Command, Stdio},
        thread,
        time::Duration,
    };

    #[test]
    fn job_object_terminates_attached_process() {
        let mut child = Command::new("cmd.exe")
            .args(["/C", "ping 127.0.0.1 -n 30 > nul"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .expect("start child process");
        let job = WindowsProcessJob::attach(&child).expect("assign child to job");
        job.terminate();
        for _ in 0..20 {
            if child.try_wait().expect("poll child").is_some() {
                return;
            }
            thread::sleep(Duration::from_millis(50));
        }
        let _ = child.kill();
        panic!("terminating the job object should terminate its child process");
    }
}

#[cfg(not(windows))]
struct NoopProcessJob;

#[cfg(not(windows))]
impl ProcessTreeJob for NoopProcessJob {
    fn terminate(&self) {}
}

fn report_status(creds: &Credentials, run: &Run, status: &str) {
    let _ = Client::new().post(format!("{}/api/v1/executions/{}/status", creds.base_url.trim_end_matches('/'), run.execution_id))
        .json(&json!({"agentId": creds.agent_id, "leaseToken": run.lease.token, "leaseGeneration": run.lease.generation, "status": status})).send();
}

fn finish_failure(creds: &Credentials, run: &Run, code: &str, message: &str) -> Result<(), String> {
    if let Ok(root) = agent::data_dir() {
        if let Ok(spool) = LogSpool::open(root.join("spool").join("agent.sqlite3")) {
            let _ = spool.register_lease(
                &run.execution_id,
                &creds.agent_id,
                &SpoolLease {
                    token: run.lease.token.clone(),
                    generation: run.lease.generation,
                },
            );
            let _ = spool.append(&run.execution_id, &json!({"eventId": Uuid::new_v4().simple().to_string(), "eventTime": Utc::now().to_rfc3339_opts(SecondsFormat::Millis, true), "logSource": "PLATFORM", "level": "ERROR", "event": "agent.execution_failed", "message": "Agent 执行准备失败", "fields": {"errorCode": code}}));
            let _ = flush_execution_logs(
                creds,
                &spool,
                &run.execution_id,
                &creds.agent_id,
                &run.lease.token,
                run.lease.generation,
            );
        }
    }
    finish(
        creds,
        run,
        json!({"status": "FAILED", "exitCode": -1, "output": null, "errorCode": code, "errorMessage": message.chars().take(2000).collect::<String>()}),
    )
}

fn finish(creds: &Credentials, run: &Run, payload: Value) -> Result<(), String> {
    let spool = agent::data_dir()
        .map_err(|_| "AGENT_USER_DATA_DIRECTORY_UNAVAILABLE".to_string())
        .and_then(|root| LogSpool::open(root.join("spool").join("agent.sqlite3")))?;
    let lease = SpoolLease {
        token: run.lease.token.clone(),
        generation: run.lease.generation,
    };
    spool.save_completion(&run.execution_id, &creds.agent_id, &lease, &payload)?;
    let response = Client::new().post(format!("{}/api/v1/executions/{}/complete", creds.base_url.trim_end_matches('/'), run.execution_id))
        .json(&json!({"agentId": creds.agent_id, "leaseToken": run.lease.token, "leaseGeneration": run.lease.generation, "exitCode": payload.get("exitCode").and_then(Value::as_i64).unwrap_or(-1), "status": payload.get("status").and_then(Value::as_str).unwrap_or("FAILED"), "output": payload.get("output").cloned().unwrap_or(Value::Null), "errorCode": payload.get("errorCode").cloned().unwrap_or(Value::Null), "errorMessage": payload.get("errorMessage").cloned().unwrap_or(Value::Null)})).send()
        .map_err(|_| "EXECUTION_COMPLETE_REQUEST_FAILED".to_string())?;
    if !response.status().is_success() {
        return Err(format!(
            "EXECUTION_COMPLETE_HTTP_{}",
            response.status().as_u16()
        ));
    }
    spool.acknowledge_completion(&run.execution_id)?;
    Ok(())
}

fn validate_schema(value: &Value, schema: Option<&Value>) -> bool {
    let Some(schema) = schema else { return true };
    match schema.get("type").and_then(Value::as_str) {
        Some("object") if !value.is_object() => return false,
        Some("array") if !value.is_array() => return false,
        Some("string") if !value.is_string() => return false,
        Some("boolean") if !value.is_boolean() => return false,
        Some("integer") if !value.as_i64().is_some() => return false,
        Some("number") if !value.is_number() => return false,
        _ => {}
    }
    if let Some(required) = schema.get("required").and_then(Value::as_array) {
        if let Some(object) = value.as_object() {
            if required
                .iter()
                .filter_map(Value::as_str)
                .any(|key| !object.contains_key(key))
            {
                return false;
            }
        }
    }
    if let (Some(object), Some(properties)) = (
        value.as_object(),
        schema.get("properties").and_then(Value::as_object),
    ) {
        for (key, child_schema) in properties {
            if let Some(child) = object.get(key) {
                if !validate_schema(child, Some(child_schema)) {
                    return false;
                }
            }
        }
    }
    if let Some(allowed) = schema.get("enum").and_then(Value::as_array) {
        if !allowed.contains(value) {
            return false;
        }
    }
    true
}

fn update_status(app: &AppHandle, update: impl FnOnce(&mut AgentStatus)) {
    let state = app.state::<AgentState>();
    if let Ok(mut status) = state.status.lock() {
        update(&mut status);
        let snapshot = status.clone();
        drop(status);
        let _ = app.emit("agent-status", snapshot);
    };
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

#[cfg(test)]
mod tests {
    use super::{
        claim, decode_process_line, log_entry, normalize_pypi_index, parse_claim, pypi_index_from,
        safe_extract, send_logs, validate_schema, Lease, Run, DEFAULT_PYPI_INDEX,
    };
    use crate::credentials::Credentials;
    use serde_json::json;
    use std::{io::Write, path::Path};
    use zip::{write::SimpleFileOptions, ZipWriter};

    #[test]
    fn managed_profile_spec_uses_bound_center_and_rejects_unsafe_identity() {
        let source = json!({"managedProfile":true,"profileId":"01KAAAAAAA0000000000000000",
            "originType":"003","browserType":"chrome","generation":1,"environmentRevision":1,
            "serviceScope":"http://other.invalid","profileDir":"C:/unexpected"});
        let safe = super::managed_browser_spec(&source, "https://center.test/").unwrap();
        assert_eq!(safe["serviceScope"], "https://center.test");
        assert!(safe.get("profileDir").is_none());
        assert_eq!(safe["keepOpen"], false);
        let mut bad = source.clone();
        bad["profileId"] = json!("../../escape");
        assert!(super::managed_browser_spec(&bad, "https://center.test").is_err());
    }

    #[test]
    fn result_schema_checks_nested_required_and_types() {
        let schema =
            json!({"type":"object","required":["ok"],"properties":{"ok":{"type":"boolean"}}});
        assert!(validate_schema(&json!({"ok":true}), Some(&schema)));
        assert!(!validate_schema(&json!({"ok":"yes"}), Some(&schema)));
        assert!(!validate_schema(&json!({}), Some(&schema)));
    }

    #[test]
    fn package_extraction_rejects_parent_traversal() {
        let mut bytes = std::io::Cursor::new(Vec::new());
        {
            let mut zip = ZipWriter::new(&mut bytes);
            zip.start_file("../outside.txt", SimpleFileOptions::default())
                .unwrap();
            zip.write_all(b"bad").unwrap();
            zip.finish().unwrap();
        }
        let target = tempfile::tempdir().unwrap();
        assert_eq!(
            safe_extract(bytes.get_ref(), target.path()).unwrap_err(),
            "PACKAGE_PATH_INVALID"
        );
    }

    #[test]
    fn claim_response_maps_execution_and_lease_contract() {
        let credentials = Credentials {
            base_url: "http://center.test/".into(),
            agent_id: "AGENT01".into(),
            token: "device-token".into(),
            name: "worker".into(),
            fingerprint: "fingerprint".into(),
        };
        let claim = json!({
            "execution": {"id":"EXEC01", "inputSnapshot":{"excelPath":"rpa-file://FILE01"}},
            "lease": {"token":"lease-token", "generation":2},
            "artifact": {"downloadUrl":"/api/v1/process-versions/VERSION01/artifact", "sha256":"a".repeat(64)},
            "manifest": {"code":"demo", "version":"1.2.0", "runtime":{"python":"3.12", "entrypoint":"main.py", "lockHash":"lock"}},
            "parameters": {"excelPath":"rpa-file://FILE01"},
            "inputFiles": [], "browser": {}, "resultEnabled": false
        });
        let run = parse_claim(&credentials, claim).expect("claim parses");
        assert_eq!(run.execution_id, "EXEC01");
        assert_eq!(run.lease.generation, 2);
        assert_eq!(run.code, "demo");
        assert_eq!(
            run.artifact_url,
            "http://center.test/api/v1/process-versions/VERSION01/artifact"
        );
        assert_eq!(run.parameters["excelPath"], "rpa-file://FILE01");
    }

    #[test]
    fn empty_claim_posts_the_bound_agent_id_to_center() {
        use std::{
            io::{Read, Write},
            net::TcpListener,
            thread,
        };
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind mock center");
        let address = listener.local_addr().unwrap();
        let server = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = vec![0; 8192];
            let size = stream.read(&mut request).unwrap();
            let request = String::from_utf8_lossy(&request[..size]);
            assert!(request.starts_with("POST /api/v1/executions/claim "));
            assert!(request.contains("\"agentId\":\"AGENT01\""));
            let body = r#"{"execution":null}"#;
            write!(stream, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}", body.len(), body).unwrap();
        });
        let credentials = Credentials {
            base_url: format!("http://{address}"),
            agent_id: "AGENT01".into(),
            token: "device-token".into(),
            name: "worker".into(),
            fingerprint: "fingerprint".into(),
        };
        assert!(claim(&credentials).unwrap().is_none());
        server.join().unwrap();
    }

    #[test]
    fn dependency_index_defaults_to_tsinghua_and_allows_override() {
        assert_eq!(pypi_index_from(None).unwrap(), DEFAULT_PYPI_INDEX);
        assert_eq!(
            pypi_index_from(Some("https://mirror.example/simple/")).unwrap(),
            "https://mirror.example/simple"
        );
        assert_eq!(
            normalize_pypi_index("file:///tmp/index").unwrap_err(),
            "PYPI_INDEX_URL_INVALID"
        );
    }

    #[test]
    fn virtual_environment_creation_targets_the_directory_used_by_sync() {
        let venv = Path::new(r"C:\Users\agent\AppData\Local\RpaAgent\envs\env-hash\venv");
        let args = super::create_venv_args("3.12.4", venv);
        let sync_python = venv.join("Scripts").join("python.exe");

        assert_eq!(args[0], "venv");
        assert_eq!(args[1], "--python");
        assert_eq!(args[2], "3.12.4");
        assert_eq!(Path::new(&args[3]), venv);
        assert!(sync_python.starts_with(Path::new(&args[3])));
    }

    #[test]
    fn uv_output_is_summarized_to_one_log_detail() {
        let error = b"Resolved 25 packages\r\nInstalled 25 packages\r\n";
        assert_eq!(
            super::uv_progress_message("environment.uv_sync"),
            "正在安装流程依赖"
        );
        assert_eq!(
            super::uv_result_message("environment.uv_sync", true),
            "流程依赖安装完成"
        );
        assert_eq!(
            super::uv_result_message("environment.uv_sync", false),
            "流程依赖安装失败"
        );
        assert_eq!(
            super::output_last_line(error).as_deref(),
            Some("Installed 25 packages")
        );
    }

    #[test]
    fn process_output_reader_keeps_utf8_and_survives_invalid_bytes() {
        assert_eq!(decode_process_line("价格缺失\n".as_bytes()), "价格缺失");
        assert!(decode_process_line(&[0x94, b'X']).contains('\u{fffd}'));
    }

    #[test]
    fn consecutive_output_lines_are_kept_in_one_multiline_log_message() {
        let mut logs = Vec::new();
        super::append_output_line(&mut logs, "stderr", "Traceback (most recent call last):");
        super::append_output_line(&mut logs, "stderr", "  File \"worker.py\", line 12");
        super::append_output_line(&mut logs, "stderr", "ValueError: failed");

        assert_eq!(logs.len(), 1);
        assert_eq!(logs[0]["message"], "Traceback (most recent call last):\n  File \"worker.py\", line 12\nValueError: failed");
    }

    #[test]
    fn structured_json_log_events_remain_separate() {
        let mut logs = Vec::new();
        super::append_output_line(&mut logs, "stdout", r#"{"event":"one","message":"first"}"#);
        super::append_output_line(&mut logs, "stdout", r#"{"event":"two","message":"second"}"#);

        assert_eq!(logs.len(), 2);
    }

    #[test]
    fn log_batches_stay_within_center_byte_and_entry_limits() {
        let entries = (0..20)
            .map(|index| log_entry("stdout", &format!("{index}:{}", "价格".repeat(8000))))
            .collect::<Vec<_>>();
        let mut remaining = entries.as_slice();
        let mut batches = Vec::new();
        while !remaining.is_empty() {
            let batch = super::log_batch(remaining).unwrap();
            let encoded = serde_json::to_vec(&batch).unwrap();
            assert!(encoded.len() <= super::MAX_LOG_BATCH_BYTES);
            assert!(batch.len() <= super::MAX_LOG_BATCH_ENTRIES);
            remaining = &remaining[batch.len()..];
            batches.push(batch.len());
        }
        assert!(batches.len() > 1);
        assert_eq!(batches.iter().sum::<usize>(), entries.len());
    }

    #[test]
    fn log_upload_error_includes_center_error_code() {
        assert_eq!(
            super::log_upload_http_error(
                reqwest::StatusCode::UNPROCESSABLE_ENTITY,
                r#"{"code":"LOG_BATCH_TOO_LARGE"}"#
            ),
            "LOG_UPLOAD_HTTP_422:LOG_BATCH_TOO_LARGE"
        );
    }

    #[test]
    fn rejected_process_logs_retry_without_new_child_output() {
        use std::{
            io::{ErrorKind, Read},
            net::TcpListener,
            thread,
            time::{Duration, Instant},
        };

        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        let server = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0; 4096];
            let size = stream.read(&mut request).unwrap();
            assert!(String::from_utf8_lossy(&request[..size])
                .starts_with("POST /api/v1/executions/EXEC01/logs:batch "));
            let body = r#"{"code":"LOG_BATCH_TOO_LARGE"}"#;
            write!(
                stream,
                "HTTP/1.1 422 Unprocessable Entity\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            )
                .unwrap();
            listener.set_nonblocking(true).unwrap();
            let deadline = Instant::now() + Duration::from_secs(2);
            let (mut stream, _) = loop {
                match listener.accept() {
                    Ok(connection) => break connection,
                    Err(error) if error.kind() == ErrorKind::WouldBlock => {
                        assert!(Instant::now() < deadline, "outbox was not retried");
                        thread::sleep(Duration::from_millis(10));
                    }
                    Err(error) => panic!("failed to accept retry: {error}"),
                }
            };
            let mut request = [0; 4096];
            let size = stream.read(&mut request).unwrap();
            let request = String::from_utf8_lossy(&request[..size]);
            let body = request.split_once("\r\n\r\n").unwrap().1;
            let body: serde_json::Value = serde_json::from_str(body).unwrap();
            let entries = body["entries"].as_array().unwrap();
            assert_eq!(entries.len(), 1);
            assert_eq!(entries[0]["logSource"], "PROCESS");
            assert_eq!(entries[0]["message"], "process log");
            let ack = json!({"acknowledgedEventIds": [entries[0]["eventId"].clone()]}).to_string();
            write!(
                stream,
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                ack.len(),
                ack
            )
            .unwrap();
        });

        let directory = tempfile::tempdir().unwrap();
        let spool = crate::spool::LogSpool::open(directory.path().join("agent.sqlite3")).unwrap();
        let credentials = Credentials {
            base_url: format!("http://{address}"),
            agent_id: "AGENT01".into(),
            token: "device-token".into(),
            name: "worker".into(),
            fingerprint: "fingerprint".into(),
        };
        let run = Run {
            execution_id: "EXEC01".into(),
            process_name: "demo".into(),
            version: "1.0.0".into(),
            python: "3.12".into(),
            entrypoint: "main.py".into(),
            code: "demo".into(),
            artifact_url: "http://center.test/package.zip".into(),
            artifact_hash: "a".repeat(64),
            lock_hash: "b".repeat(64),
            parameters: json!({}),
            input_files: vec![],
            browser: json!({}),
            result_enabled: false,
            result_schema: None,
            timeout_seconds: 60,
            lease: Lease {
                token: "lease-token".into(),
                generation: 1,
            },
        };
        spool
            .register_lease(
                &run.execution_id,
                &credentials.agent_id,
                &crate::spool::SpoolLease {
                    token: run.lease.token.clone(),
                    generation: run.lease.generation,
                },
            )
            .unwrap();

        let result = send_logs(
            &credentials,
            &run,
            &spool,
            &[log_entry("stdout", "process log")],
        );

        assert!(matches!(
            result,
            Err(super::LogSendError::Delivery(ref error))
                if error == "LOG_UPLOAD_HTTP_422:LOG_BATCH_TOO_LARGE"
        ));
        let pending = spool.pending_logs(&run.execution_id, 10).unwrap();
        assert_eq!(pending.len(), 1);
        assert_eq!(pending[0]["logSource"], "PROCESS");
        assert_eq!(pending[0]["message"], "process log");
        send_logs(&credentials, &run, &spool, &[]).unwrap();
        server.join().unwrap();
        assert!(spool
            .pending_logs(&run.execution_id, 10)
            .unwrap()
            .is_empty());
    }

    #[test]
    fn oversized_process_output_is_split_across_http_batches() {
        use std::{
            io::{Read, Write},
            net::{TcpListener, TcpStream},
            thread,
        };

        fn read_request(stream: &mut TcpStream) -> serde_json::Value {
            let mut request = Vec::new();
            let mut buffer = [0; 8192];
            let (body_start, content_length) = loop {
                let size = stream.read(&mut buffer).unwrap();
                assert!(size > 0);
                request.extend_from_slice(&buffer[..size]);
                if let Some(index) = request.windows(4).position(|part| part == b"\r\n\r\n") {
                    let headers = String::from_utf8_lossy(&request[..index]);
                    let length = headers
                        .lines()
                        .find_map(|line| {
                            let (name, value) = line.split_once(':')?;
                            name.eq_ignore_ascii_case("content-length")
                                .then(|| value.trim().parse::<usize>().unwrap())
                        })
                        .unwrap();
                    break (index + 4, length);
                }
            };
            while request.len() < body_start + content_length {
                let size = stream.read(&mut buffer).unwrap();
                assert!(size > 0);
                request.extend_from_slice(&buffer[..size]);
            }
            serde_json::from_slice(&request[body_start..body_start + content_length]).unwrap()
        }

        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        let server = thread::spawn(move || {
            let mut total = 0;
            let mut batches = 0;
            while total < 20 {
                let (mut stream, _) = listener.accept().unwrap();
                let body = read_request(&mut stream);
                let entries = body["entries"].as_array().unwrap();
                assert!(!entries.is_empty());
                assert!(entries.len() <= super::MAX_LOG_BATCH_ENTRIES);
                assert!(serde_json::to_vec(entries).unwrap().len() <= super::MAX_LOG_BATCH_BYTES);
                assert!(entries.iter().all(|entry| entry["logSource"] == "PROCESS"));
                total += entries.len();
                batches += 1;
                let ack = json!({
                    "acknowledgedEventIds": entries.iter().map(|entry| entry["eventId"].clone()).collect::<Vec<_>>()
                })
                .to_string();
                write!(
                    stream,
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                    ack.len(),
                    ack
                )
                .unwrap();
            }
            assert!(batches > 1);
        });

        let directory = tempfile::tempdir().unwrap();
        let spool = crate::spool::LogSpool::open(directory.path().join("agent.sqlite3")).unwrap();
        let credentials = Credentials {
            base_url: format!("http://{address}"),
            agent_id: "AGENT01".into(),
            token: "device-token".into(),
            name: "worker".into(),
            fingerprint: "fingerprint".into(),
        };
        let run = Run {
            execution_id: "EXEC01".into(),
            process_name: "demo".into(),
            version: "1.0.0".into(),
            python: "3.12".into(),
            entrypoint: "main.py".into(),
            code: "demo".into(),
            artifact_url: "http://center.test/package.zip".into(),
            artifact_hash: "a".repeat(64),
            lock_hash: "b".repeat(64),
            parameters: json!({}),
            input_files: vec![],
            browser: json!({}),
            result_enabled: false,
            result_schema: None,
            timeout_seconds: 60,
            lease: Lease {
                token: "lease-token".into(),
                generation: 1,
            },
        };
        spool
            .register_lease(
                &run.execution_id,
                &credentials.agent_id,
                &crate::spool::SpoolLease {
                    token: run.lease.token.clone(),
                    generation: run.lease.generation,
                },
            )
            .unwrap();
        let entries = (0..20)
            .map(|index| log_entry("stdout", &format!("{index}:{}", "价格".repeat(8000))))
            .collect::<Vec<_>>();

        send_logs(&credentials, &run, &spool, &entries).unwrap();

        server.join().unwrap();
        assert!(spool
            .pending_logs(&run.execution_id, 100)
            .unwrap()
            .is_empty());
    }

    #[test]
    fn real_child_stdout_and_stderr_reach_center_as_process_logs() {
        use std::{
            io::{Read, Write},
            net::TcpListener,
            process::{Command, Stdio},
            sync::mpsc,
            thread,
            time::Duration,
        };

        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        let server = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = Vec::new();
            let mut buffer = [0; 4096];
            let (header_end, content_length) = loop {
                let size = stream.read(&mut buffer).unwrap();
                assert!(size > 0);
                request.extend_from_slice(&buffer[..size]);
                if let Some(index) = request.windows(4).position(|part| part == b"\r\n\r\n") {
                    let headers = String::from_utf8_lossy(&request[..index]);
                    let length = headers
                        .lines()
                        .find_map(|line| {
                            let (name, value) = line.split_once(':')?;
                            name.eq_ignore_ascii_case("content-length")
                                .then(|| value.trim().parse::<usize>().unwrap())
                        })
                        .unwrap();
                    break (index + 4, length);
                }
            };
            while request.len() < header_end + content_length {
                let size = stream.read(&mut buffer).unwrap();
                assert!(size > 0);
                request.extend_from_slice(&buffer[..size]);
            }
            let body: serde_json::Value =
                serde_json::from_slice(&request[header_end..header_end + content_length]).unwrap();
            let entries = body["entries"].as_array().unwrap();
            assert_eq!(entries.len(), 2);
            assert!(entries.iter().all(|entry| entry["logSource"] == "PROCESS"));
            assert!(entries
                .iter()
                .any(|entry| entry["message"] == "stdout-marker"));
            assert!(entries
                .iter()
                .any(|entry| entry["message"] == "stderr-marker"));
            let ack = json!({
                "acknowledgedEventIds": entries.iter().map(|entry| entry["eventId"].clone()).collect::<Vec<_>>()
            })
            .to_string();
            write!(
                stream,
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                ack.len(),
                ack
            )
            .unwrap();
        });

        let mut child = Command::new("powershell.exe")
            .args([
                "-NoProfile",
                "-Command",
                "[Console]::Out.WriteLine('stdout-marker'); [Console]::Error.WriteLine('stderr-marker')",
            ])
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let (tx, rx) = mpsc::channel();
        super::spawn_reader(child.stdout.take(), "stdout", tx.clone());
        super::spawn_reader(child.stderr.take(), "stderr", tx.clone());
        drop(tx);
        let mut entries = Vec::new();
        let mut ended_streams = 0;
        while ended_streams < 2 {
            let (channel, line) = rx.recv_timeout(Duration::from_secs(3)).unwrap();
            if line == "\0" {
                ended_streams += 1;
            } else {
                entries.push(log_entry(&channel, &line));
            }
        }
        assert!(child.wait().unwrap().success());

        let directory = tempfile::tempdir().unwrap();
        let spool = crate::spool::LogSpool::open(directory.path().join("agent.sqlite3")).unwrap();
        let credentials = Credentials {
            base_url: format!("http://{address}"),
            agent_id: "AGENT01".into(),
            token: "device-token".into(),
            name: "worker".into(),
            fingerprint: "fingerprint".into(),
        };
        let run = Run {
            execution_id: "EXEC01".into(),
            process_name: "demo".into(),
            version: "1.0.0".into(),
            python: "3.12".into(),
            entrypoint: "main.py".into(),
            code: "demo".into(),
            artifact_url: "http://center.test/package.zip".into(),
            artifact_hash: "a".repeat(64),
            lock_hash: "b".repeat(64),
            parameters: json!({}),
            input_files: vec![],
            browser: json!({}),
            result_enabled: false,
            result_schema: None,
            timeout_seconds: 60,
            lease: Lease {
                token: "lease-token".into(),
                generation: 1,
            },
        };
        spool
            .register_lease(
                &run.execution_id,
                &credentials.agent_id,
                &crate::spool::SpoolLease {
                    token: run.lease.token.clone(),
                    generation: run.lease.generation,
                },
            )
            .unwrap();

        send_logs(&credentials, &run, &spool, &entries).unwrap();

        server.join().unwrap();
        assert!(spool
            .pending_logs(&run.execution_id, 10)
            .unwrap()
            .is_empty());
    }
}
