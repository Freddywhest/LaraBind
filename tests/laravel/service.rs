
pub fn allowed(id: i64) -> bool { id == 7 }
pub fn normalize(name: String) -> String { name.trim().to_uppercase() }
pub fn block(bytes: Vec<u8>) -> Vec<u8> { bytes }
pub fn invert(mut bytes: Vec<u8>) -> Vec<u8> {
    for byte in &mut bytes { *byte = !*byte; }
    bytes
}

struct Entry {
    name: String,
    enabled: bool,
}

pub fn entry_fields(name: String, enabled: bool) -> Vec<String> {
    let model = Entry { name, enabled };
    vec![model.name, model.enabled.to_string()]
}

pub fn doubled(values: Vec<i64>) -> Vec<i64> {
    use std::time::{Instant, Duration};
    larabind_rust_adapter::parallel::map(&values, 2, Instant::now()+Duration::from_secs(5),
        |value| value.checked_mul(2).expect("integer overflow")).expect("parallel operation failed")
}

pub fn can_map(count: i64) -> bool {
    use std::time::{Instant, Duration};
    larabind_rust_adapter::parallel::map(&[1,2,3,4], count as usize,
        Instant::now()+Duration::from_secs(5), |value| *value).is_ok()
}
