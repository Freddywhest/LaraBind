use std::time::{Duration, Instant};
use larabind_rust_adapter::parallel;

pub fn chunk_lengths(blocks: Vec<String>) -> Result<Vec<i64>, String> {
    let deadline = Instant::now() + Duration::from_secs(2);
    parallel::map(&blocks, 4, deadline, |chunk| chunk.len() as i64)
    .map_err(|err| format!("{err:?}"))
}
