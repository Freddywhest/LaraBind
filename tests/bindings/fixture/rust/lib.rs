pub fn add(left: i64, right: i64) -> i64 { left + right }
pub fn text_list(values: Vec<String>) -> Vec<String> { values }
pub fn flip(flag: bool) -> bool { !flag }
pub fn echo_bytes(value: Vec<u8>) -> Vec<u8> { value }
pub mod nested { pub fn unit() {} }
fn private() {}
pub(crate) fn restricted() {}
#[larabind::ignore]
pub mod ignored { pub fn hidden() {} }
pub fn configured_out() {}
pub async fn unsupported() {}
#[cfg(feature = "test-only")]
pub fn conditional() {}
pub fn optional(value: Option<i64>) -> Option<i64> { value }
pub fn reverse(mut values: Vec<i64>) -> Vec<i64> { values.reverse(); values }
pub fn checked(value: i64) -> Result<i64, String> {
    if value < 0 { Err("private fixture data".into()) } else { Ok(value) }
}
pub fn validate(flag: bool) -> Result<(), String> {
    if flag { Ok(()) } else { Err("private fixture data".into()) }
}

pub fn maybe_text(value: Option<String>) -> Option<String> { value }

use std::collections::BTreeMap;
pub fn text_map(values: BTreeMap<String, String>) -> BTreeMap<String, String> { values }
