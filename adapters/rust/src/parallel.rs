//! Synchronous, ordered native work. Never pass PHP references into a task.
use std::time::Instant;

#[derive(Debug, PartialEq)]
pub enum Error {
    InvalidLimit,
    Capacity,
    Deadline,
    Worker,
}

use std::sync::Mutex;

struct Budget {
    limit: usize,
    active: usize,
}

static BUDGET: Mutex<Budget> = Mutex::new(Budget {
    limit: 32,
    active: 0,
});

/// Configure the aggregate Rust provider while no map is in flight.
pub fn set_worker_limit(limit: usize) -> Result<(), Error> {
    if !(1..=32).contains(&limit) {
        return Err(Error::InvalidLimit);
    }
    let mut budget = BUDGET.lock().map_err(|_| Error::Worker)?;
    if budget.active != 0 {
        return Err(Error::Capacity);
    }
    budget.limit = limit;
    Ok(())
}

struct Reservation(usize);

impl Reservation {
    fn acquire(count: usize) -> Result<Self, Error> {
        let mut budget = BUDGET.lock().map_err(|_| Error::Worker)?;
        if count > budget.limit - budget.active {
            return Err(Error::Capacity);
        }
        budget.active += count;
        Ok(Self(count))
    }
}

impl Drop for Reservation {
    fn drop(&mut self) {
        BUDGET.lock().unwrap_or_else(|e| e.into_inner()).active -= self.0;
    }
}

pub fn map<T: Sync, U: Send>(
    input: &[T],
    limit: usize,
    deadline: Instant,
    operation: impl Fn(&T) -> U + Sync,
) -> Result<Vec<U>, Error> {
    if !(1..=32).contains(&limit) || input.len() > 65536 {
        return Err(Error::InvalidLimit);
    }
    if input.is_empty() {
        return Ok(Vec::new());
    }
    let chunk_size = input.len().div_ceil(limit);
    let _reservation = Reservation::acquire(input.len().div_ceil(chunk_size))?;
    std::thread::scope(|scope| {
        let mut handles = Vec::new();
        let operation = &operation;
        for chunk in input.chunks(chunk_size) {
            let worker = std::thread::Builder::new().spawn_scoped(scope, move || {
                let mut output = Vec::with_capacity(chunk.len());
                for item in chunk {
                    if Instant::now() >= deadline {
                        return Err(Error::Deadline);
                    }
                    output.push(operation(item));
                }
                Ok(output)
            });
            handles.push(worker);
        }
        let mut output = Vec::with_capacity(input.len());
        let mut failure = None;
        for handle in handles {
            match handle.ok().and_then(|thread| thread.join().ok()) {
                Some(Ok(chunk)) => output.extend(chunk),
                Some(Err(err)) => failure = Some(err),
                None => failure = Some(Error::Worker),
            }
        }
        if let Some(error) = failure {
            Err(error)
        } else if Instant::now() >= deadline {
            Err(Error::Deadline)
        } else {
            Ok(output)
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering::SeqCst};
    use std::time::Duration;

    #[test]
    fn bounded_scoped_work() {
        let end = Instant::now() + Duration::from_secs(5);
        assert_eq!(set_worker_limit(0), Err(Error::InvalidLimit));
        set_worker_limit(2).unwrap();
        let nested = map(&[1, 2], 2, end, |_| {
            assert_eq!(set_worker_limit(3), Err(Error::Capacity));
            map(&[1], 1, end, |_| ())
        });
        assert_eq!(nested, Ok(vec![Err(Error::Capacity), Err(Error::Capacity)]));
        assert_eq!(map(&[1, 2, 3], 3, end, |_| ()), Err(Error::Capacity));
        let active = AtomicUsize::new(0);
        let peak = AtomicUsize::new(0);
        let result = map(&[3, 2, 1, 0], 2, end, |n| {
            peak.fetch_max(active.fetch_add(1, SeqCst) + 1, SeqCst);
            std::thread::sleep(Duration::from_millis(3));
            active.fetch_sub(1, SeqCst);
            n * 2
        });
        assert_eq!(result, Ok(vec![6, 4, 2, 0]));
        assert!(peak.load(SeqCst) <= 2);
        assert_eq!(active.load(SeqCst), 0);
        assert_eq!(map(&[1], 0, end, |_| ()), Err(Error::InvalidLimit));
        assert_eq!(map(&[1], 1, Instant::now(), |_| ()), Err(Error::Deadline));
        assert_eq!(
            map(&[1], 1, end, |_| -> () { panic!() }),
            Err(Error::Worker)
        );
        set_worker_limit(32).unwrap();
    }
}
