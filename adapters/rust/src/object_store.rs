use crate::{Call, INVALID_HANDLE, OK, Status};
use std::collections::BTreeMap;
use std::ffi::c_void;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::{Arc, Mutex};

type Entries<T> = BTreeMap<u64, Arc<Mutex<T>>>;

/// A native owner store. Keep it at a process-lifetime address for every
/// engine that can refer to its entries. No object's address enters the ABI.
pub struct ObjectStore<T> {
    owner: u32,
    kind: u32,
    entries: Mutex<Entries<T>>,
}

impl<T: Send + 'static> ObjectStore<T> {
    pub const fn new(owner: u32, kind: u32) -> Self {
        Self { owner, kind, entries: Mutex::new(BTreeMap::new()) }
    }

    pub fn len(&self) -> usize {
        self.entries.lock().unwrap_or_else(|error| error.into_inner()).len()
    }

    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }

    pub fn insert(&'static self, call: &Call<'_>, value: T) -> Result<u64, Status> {
        let entry = Arc::new(Mutex::new(value));
        let mut entries = self.entries.lock().map_err(|_| INVALID_HANDLE)?;
        let mut token = 0;
        // The store address is static. The callback removes the entry on
        // final release or scope teardown, before its owning image can unload.
        let status = unsafe {
            (call.api.handle_new_owned)(
                call.engine, call.context, self.owner, self.kind, drop_entry::<T>,
                std::ptr::from_ref(self).cast_mut().cast(), &mut token,
            )
        };
        if status != OK {
            return Err(status);
        }
        entries.insert(token, entry);
        Ok(token)
    }

    pub fn with<R>(
        &self, call: &Call<'_>, token: u64, operation: impl FnOnce(&mut T) -> R,
    ) -> Result<R, Status> {
        self.op(call, 1, token)?;
        let entry = self.entries.lock().map_err(|_| INVALID_HANDLE)?
            .get(&token).cloned().ok_or(INVALID_HANDLE)?;
        // A synchronous reentrant borrow fails instead of waiting on itself.
        // The private Arc pins an operation already in flight during release.
        let mut value = entry.try_lock().map_err(|_| INVALID_HANDLE)?;
        Ok(operation(&mut value))
    }

    pub fn retain(&self, call: &Call<'_>, token: u64) -> Result<(), Status> {
        self.op(call, 2, token)
    }

    pub fn release(&self, call: &Call<'_>, token: u64) -> Result<(), Status> {
        self.op(call, 3, token)
    }

    fn op(&self, call: &Call<'_>, operation: u32, mut token: u64) -> Result<(), Status> {
        let status = unsafe {
            (call.api.handle_op)(
                call.engine, call.context, operation, self.owner, self.kind, &mut token,
            )
        };
        if status == OK { Ok(()) } else { Err(status) }
    }
}

unsafe extern "C" fn drop_entry<T: Send + 'static>(store: *mut c_void, token: u64) {
    // Only insert registers this trampoline, with the matching static store.
    let store = unsafe { &*store.cast::<ObjectStore<T>>() };
    let entry = store.entries.lock().unwrap_or_else(|error| error.into_inner()).remove(&token);
    // A user's destructor may panic. Never unwind through the host ABI.
    let result = catch_unwind(AssertUnwindSafe(|| drop(entry)));
    if let Err(payload) = result {
        // A user-defined panic payload can itself panic during destruction.
        std::mem::forget(payload);
    }
}
