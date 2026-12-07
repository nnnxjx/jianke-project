use anyhow::{Context, Result};
use keyring::Entry;
use serde::{Deserialize, Serialize};

const SERVICE: &str = "com.company.rpa-agent";
const ACCOUNT: &str = "machine-credentials";

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Credentials {
    pub base_url: String,
    pub agent_id: String,
    pub token: String,
    pub name: String,
    pub fingerprint: String,
}

fn entry() -> Result<Entry> {
    Entry::new(SERVICE, ACCOUNT).context("CREDENTIAL_STORE_UNAVAILABLE")
}

pub fn save(value: &Credentials) -> Result<()> {
    entry()?.set_password(&serde_json::to_string(value)?)?;
    Ok(())
}

pub fn load() -> Result<Option<Credentials>> {
    match entry()?.get_password() {
        Ok(raw) => Ok(Some(
            serde_json::from_str(&raw).context("CREDENTIAL_STORE_INVALID")?,
        )),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(error) => Err(error.into()),
    }
}
