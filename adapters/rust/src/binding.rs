use super::{Call, INVALID, OK, Payload, Span, Status, Value};
use std::{
    collections::BTreeMap,
    ffi::c_void,
    ptr, slice,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

#[derive(Clone, Debug, PartialEq)]
pub enum Scalar {
    Unit,
    Bool(bool),
    I64(i64),
    F64(f64),
    Text(String),
    Bytes(Vec<u8>),
    Handle(u64),
}

impl Scalar {
    fn view(&self) -> Value {
        let (tag, payload) = match self {
            Self::Unit => (0, Payload { integer: 0 }),
            Self::Bool(v) => (1, Payload { boolean: u64::from(*v) }),
            Self::I64(v) => (2, Payload { integer: *v }),
            Self::F64(v) => (3, Payload { floating: *v }),
            Self::Text(v) => (4, Payload { span: Span::borrowed(v.as_bytes()) }),
            Self::Bytes(v) => (5, Payload { span: Span::borrowed(v) }),
            Self::Handle(v) => (6, Payload { handle: *v }),
        };
        Value { tag, reserved: 0, payload }
    }

    /// # Safety
    /// The ABI value and any active span must be valid for the current call.
    pub unsafe fn copy_from(value: &Value) -> Result<Self, Status> {
        unsafe {
            match value.tag {
                0 => Ok(Self::Unit),
                1 if value.payload.boolean <= 1 => Ok(Self::Bool(value.payload.boolean != 0)),
                2 => Ok(Self::I64(value.payload.integer)),
                3 => Ok(Self::F64(value.payload.floating)),
                4 => Ok(Self::Text(text(value.payload.span)?)),
                5 => Ok(Self::Bytes(bytes(value.payload.span).to_vec())),
                6 if value.payload.handle != 0 => Ok(Self::Handle(value.payload.handle)),
                _ => Err(INVALID),
            }
        }
    }
}

unsafe fn bytes<'a>(span: Span) -> &'a [u8] {
    if span.len == 0 { &[] } else { unsafe { slice::from_raw_parts(span.data, span.len) } }
}

unsafe fn text(span: Span) -> Result<String, Status> {
    unsafe { str::from_utf8(bytes(span)) }.map(str::to_owned).map_err(|_| INVALID)
}

#[derive(Clone, Debug, PartialEq)]
pub struct BindingError {
    pub status: Status,
    pub language: String,
    pub code: String,
    pub message: String,
}

impl BindingError {
    pub fn unexpected() -> Self {
        Self {
            status: INVALID,
            language: "rust".into(),
            code: "SIGNATURE".into(),
            message: "Unexpected binding result".into(),
        }
    }

    pub fn conversion(path: &str, detail: impl Into<String>) -> Self {
        Self {
            status: INVALID,
            language: "rust".into(),
            code: "CONVERSION".into(),
            message: format!("{path}: {}", detail.into()),
        }
    }
}

/// Portable UTC timestamp represented as floor Unix epoch seconds plus forward nanoseconds (`0..=999_999_999`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Timestamp {
    pub seconds: i64,
    pub nanos: u32,
}

impl Timestamp {
    pub fn new(seconds: i64, nanos: u32) -> Result<Self, BindingError> {
        if nanos >= 1_000_000_000 {
            return Err(BindingError::conversion("$", "timestamp nanoseconds must be < 1_000_000_000"));
        }
        Ok(Self { seconds, nanos })
    }

    pub fn from_micros(total_micros: i64) -> Self {
        Self {
            seconds: total_micros.div_euclid(1_000_000),
            nanos: (total_micros.rem_euclid(1_000_000) as u32) * 1000,
        }
    }

    pub fn to_le_bytes(self) -> Result<[u8; 12], BindingError> {
        if self.nanos >= 1_000_000_000 {
            return Err(BindingError::conversion("$", "timestamp nanoseconds out of range"));
        }
        let mut out = [0u8; 12];
        out[..8].copy_from_slice(&self.seconds.to_le_bytes());
        out[8..].copy_from_slice(&self.nanos.to_le_bytes());
        Ok(out)
    }

    pub fn from_le_bytes(raw: [u8; 12], path: &str) -> Result<Self, BindingError> {
        let seconds = i64::from_le_bytes(raw[..8].try_into().unwrap());
        let nanos = u32::from_le_bytes(raw[8..].try_into().unwrap());
        if nanos >= 1_000_000_000 {
            return Err(BindingError::conversion(path, "timestamp nanoseconds out of range"));
        }
        Ok(Self { seconds, nanos })
    }
}

impl TryFrom<SystemTime> for Timestamp {
    type Error = BindingError;

    fn try_from(time: SystemTime) -> Result<Self, Self::Error> {
        match time.duration_since(UNIX_EPOCH) {
            Ok(d) => {
                let seconds = i64::try_from(d.as_secs())
                    .map_err(|_| BindingError::conversion("$", "SystemTime exceeds i64 epoch range"))?;
                Ok(Self { seconds, nanos: d.subsec_nanos() })
            }
            Err(err) => {
                let d = err.duration();
                let secs = i64::try_from(d.as_secs())
                    .map_err(|_| BindingError::conversion("$", "SystemTime precedes i64 epoch range"))?;
                if d.subsec_nanos() == 0 {
                    Ok(Self { seconds: -secs, nanos: 0 })
                } else {
                    let seconds = (-secs).checked_sub(1)
                        .ok_or_else(|| BindingError::conversion("$", "SystemTime precedes i64 epoch range"))?;
                    Ok(Self { seconds, nanos: 1_000_000_000 - d.subsec_nanos() })
                }
            }
        }
    }
}

impl TryFrom<Timestamp> for SystemTime {
    type Error = BindingError;

    fn try_from(ts: Timestamp) -> Result<Self, Self::Error> {
        if ts.nanos >= 1_000_000_000 {
            return Err(BindingError::conversion("$", "invalid Timestamp nanoseconds"));
        }
        if ts.seconds >= 0 {
            UNIX_EPOCH
                .checked_add(Duration::new(ts.seconds as u64, ts.nanos))
                .ok_or_else(|| BindingError::conversion("$", "Timestamp overflows platform SystemTime"))
        } else {
            let neg_secs = ts.seconds.unsigned_abs();
            let base = UNIX_EPOCH
                .checked_sub(Duration::from_secs(neg_secs))
                .ok_or_else(|| BindingError::conversion("$", "Timestamp underflows platform SystemTime"))?;
            base.checked_add(Duration::from_nanos(u64::from(ts.nanos)))
                .ok_or_else(|| BindingError::conversion("$", "Timestamp overflows platform SystemTime"))
        }
    }
}

#[derive(Default)]
struct Output {
    value: Option<Scalar>,
    error: Option<[String; 3]>,
}

unsafe extern "C" fn receive(sink: *mut c_void, value: *const Value) -> Status {
    let output = unsafe { &mut *sink.cast::<Output>() };
    match unsafe { Scalar::copy_from(&*value) } {
        Ok(value) => {
            output.value = Some(value);
            OK
        }
        Err(status) => status,
    }
}

unsafe extern "C" fn receive_error(sink: *mut c_void, language: Span, code: Span, message: Span) -> Status {
    let output = unsafe { &mut *sink.cast::<Output>() };
    match unsafe { (text(language), text(code), text(message)) } {
        (Ok(language), Ok(code), Ok(message)) => {
            output.error = Some([language, code, message]);
            OK
        }
        _ => INVALID,
    }
}

impl Call<'_> {
    pub fn request(&self, id: u64, inputs: &[Scalar]) -> Result<Scalar, BindingError> {
        let views: Vec<_> = inputs.iter().map(Scalar::view).collect();
        let mut output = Output::default();
        let status = unsafe {
            (self.api.invoke)(
                self.engine, self.context, id, views.as_ptr(), views.len(),
                ptr::from_mut(&mut output).cast(), receive, receive_error,
            )
        };
        if status == OK {
            return output.value.ok_or_else(BindingError::unexpected);
        }
        let [language, code, message] = output.error.unwrap_or_else(|| {
            ["host".into(), "ABI_STATUS".into(), format!("Invoke failed with ABI status {status}")]
        });
        Err(BindingError { status, language, code, message })
    }

    pub fn emit_scalar(&self, value: &Scalar) -> Status {
        unsafe { self.emit(&value.view()) }
    }

    pub fn emit_binding_error(&self, err: &BindingError) -> Status {
        let status = unsafe {
            (self.error)(
                self.sink,
                Span::borrowed(err.language.as_bytes()),
                Span::borrowed(err.code.as_bytes()),
                Span::borrowed(err.message.as_bytes()),
            )
        };
        if status == OK { err.status } else { status }
    }
}

const MAX_LIST_ITEMS: usize = 65_536;
const MAX_TEXT_LIST_BYTES: usize = 512 * 1024;
const MAX_WIRE_BYTES: usize = 4 * 1024 * 1024;
const MAX_DEPTH: usize = 16;

// --- Top-level fixed-width scalar & extended primitive codecs ---

macro_rules! impl_narrow_int {
    ($enc:ident, $dec:ident, $ty:ty, $label:literal) => {
        pub fn $enc(value: $ty) -> Scalar {
            Scalar::I64(i64::from(value))
        }

        pub fn $dec(value: Scalar, path: &str) -> Result<$ty, BindingError> {
            match value {
                Scalar::I64(raw) => <$ty>::try_from(raw)
                    .map_err(|_| BindingError::conversion(path, format!("value out of {} range", $label))),
                _ => Err(BindingError::conversion(path, format!("expected {}", $label))),
            }
        }
    };
}

impl_narrow_int!(encode_i8, decode_i8, i8, "i8");
impl_narrow_int!(encode_i16, decode_i16, i16, "i16");
impl_narrow_int!(encode_i32, decode_i32, i32, "i32");
impl_narrow_int!(encode_u8, decode_u8, u8, "u8");
impl_narrow_int!(encode_u16, decode_u16, u16, "u16");
impl_narrow_int!(encode_u32, decode_u32, u32, "u32");

pub fn encode_u64(value: u64) -> Scalar {
    Scalar::Bytes(value.to_le_bytes().to_vec())
}

pub fn decode_u64(value: Scalar, path: &str) -> Result<u64, BindingError> {
    match value {
        Scalar::Bytes(raw) => {
            let arr = <[u8; 8]>::try_from(raw)
                .map_err(|_| BindingError::conversion(path, "expected 8 bytes for u64"))?;
            Ok(u64::from_le_bytes(arr))
        }
        _ => Err(BindingError::conversion(path, "expected u64 bytes")),
    }
}

pub fn encode_f32(value: f32, path: &str) -> Result<Scalar, BindingError> {
    if !value.is_finite() {
        return Err(BindingError::conversion(path, "non-finite f32 rejected"));
    }
    Ok(Scalar::F64(f64::from(value)))
}

pub fn decode_f32(value: Scalar, path: &str) -> Result<f32, BindingError> {
    match value {
        Scalar::F64(raw) => {
            if !raw.is_finite() || raw.abs() > f64::from(f32::MAX) {
                return Err(BindingError::conversion(path, "float out of finite f32 range"));
            }
            if f64::from(raw as f32) != raw {
                return Err(BindingError::conversion(path, "lossy f32 conversion"));
            }
            Ok(raw as f32)
        }
        _ => Err(BindingError::conversion(path, "expected f32")),
    }
}

pub fn encode_f64(value: f64, path: &str) -> Result<Scalar, BindingError> {
    if !value.is_finite() {
        return Err(BindingError::conversion(path, "non-finite f64 rejected"));
    }
    Ok(Scalar::F64(value))
}

pub fn decode_f64(value: Scalar, path: &str) -> Result<f64, BindingError> {
    match value {
        Scalar::F64(raw) if raw.is_finite() => Ok(raw),
        Scalar::F64(_) => Err(BindingError::conversion(path, "non-finite f64 rejected")),
        _ => Err(BindingError::conversion(path, "expected f64")),
    }
}

pub fn encode_instant(value: Timestamp, path: &str) -> Result<Scalar, BindingError> {
    if value.nanos >= 1_000_000_000 {
        return Err(BindingError::conversion(path, "timestamp nanoseconds out of range"));
    }
    let mut out = Vec::with_capacity(12);
    out.extend_from_slice(&value.seconds.to_le_bytes());
    out.extend_from_slice(&value.nanos.to_le_bytes());
    Ok(Scalar::Bytes(out))
}

pub fn decode_instant(value: Scalar, path: &str) -> Result<Timestamp, BindingError> {
    match value {
        Scalar::Bytes(raw) => {
            let arr = <[u8; 12]>::try_from(raw)
                .map_err(|_| BindingError::conversion(path, "expected 12 bytes for instant"))?;
            Timestamp::from_le_bytes(arr, path)
        }
        _ => Err(BindingError::conversion(path, "expected instant bytes")),
    }
}

// --- Recursive self-delimiting wire writer & reader ---

pub struct WireWriter {
    bytes: Vec<u8>,
}

impl WireWriter {
    pub fn new() -> Self {
        Self { bytes: Vec::new() }
    }

    fn check_depth(depth: usize, path: &str) -> Result<(), BindingError> {
        if depth > MAX_DEPTH {
            return Err(BindingError::conversion(path, format!("maximum nesting depth {MAX_DEPTH} exceeded")));
        }
        Ok(())
    }

    fn push_slice(&mut self, slice: &[u8], path: &str) -> Result<(), BindingError> {
        if slice.len() > MAX_WIRE_BYTES.saturating_sub(self.bytes.len()) {
            return Err(BindingError::conversion(path, "wire payload exceeds 4 MiB limit"));
        }
        self.bytes.extend_from_slice(slice);
        Ok(())
    }

    pub fn write_bool(&mut self, v: bool, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&[u8::from(v)], path)
    }

    pub fn write_i8(&mut self, v: i8, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_u8(&mut self, v: u8, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&[v], path)
    }

    pub fn write_i16(&mut self, v: i16, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_u16(&mut self, v: u16, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_i32(&mut self, v: i32, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_u32(&mut self, v: u32, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_i64(&mut self, v: i64, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_u64(&mut self, v: u64, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_f32(&mut self, v: f32, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        if !v.is_finite() {
            return Err(BindingError::conversion(path, "non-finite f32 rejected"));
        }
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_f64(&mut self, v: f64, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        if !v.is_finite() {
            return Err(BindingError::conversion(path, "non-finite f64 rejected"));
        }
        self.push_slice(&v.to_le_bytes(), path)
    }

    pub fn write_text(&mut self, v: &str, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        let len = u32::try_from(v.len())
            .map_err(|_| BindingError::conversion(path, "UTF-8 string exceeds frame limit"))?;
        self.push_slice(&len.to_le_bytes(), path)?;
        self.push_slice(v.as_bytes(), path)
    }

    pub fn write_bytes(&mut self, v: &[u8], path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        let len = u32::try_from(v.len())
            .map_err(|_| BindingError::conversion(path, "byte buffer exceeds frame limit"))?;
        self.push_slice(&len.to_le_bytes(), path)?;
        self.push_slice(v, path)
    }

    pub fn write_instant(&mut self, v: Timestamp, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        if v.nanos >= 1_000_000_000 {
            return Err(BindingError::conversion(path, "timestamp nanoseconds out of range"));
        }
        self.push_slice(&v.seconds.to_le_bytes(), path)?;
        self.push_slice(&v.nanos.to_le_bytes(), path)
    }

    pub fn write_enum(&mut self, index: u32, path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        self.push_slice(&index.to_le_bytes(), path)
    }

    pub fn write_optional<T>(
        &mut self,
        v: &Option<T>,
        path: &str,
        depth: usize,
        mut item_fn: impl FnMut(&mut Self, &T, &str, usize) -> Result<(), BindingError>,
    ) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        match v {
            None => self.push_slice(&[0], path),
            Some(inner) => {
                self.push_slice(&[1], path)?;
                item_fn(self, inner, path, depth + 1)
            }
        }
    }

    pub fn write_list<T>(
        &mut self,
        values: &[T],
        path: &str,
        depth: usize,
        mut item_fn: impl FnMut(&mut Self, &T, &str, usize) -> Result<(), BindingError>,
    ) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        if values.len() > MAX_LIST_ITEMS {
            return Err(BindingError::conversion(path, "list exceeds 65536 items"));
        }
        self.push_slice(&(values.len() as u32).to_le_bytes(), path)?;
        for (idx, item) in values.iter().enumerate() {
            let child_path = format!("{path}[{idx}]");
            item_fn(self, item, &child_path, depth + 1)?;
        }
        Ok(())
    }

    pub fn write_text_map<V>(
        &mut self,
        values: &BTreeMap<String, V>,
        path: &str,
        depth: usize,
        mut val_fn: impl FnMut(&mut Self, &V, &str, usize) -> Result<(), BindingError>,
    ) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        if values.len() > MAX_LIST_ITEMS / 2 {
            return Err(BindingError::conversion(path, "map exceeds 32768 entries"));
        }
        self.push_slice(&(values.len() as u32).to_le_bytes(), path)?;
        for (i, (k, v)) in values.iter().enumerate() {
            if !portable_key(k) {
                return Err(BindingError::conversion(path, "map key collides with PHP integer coercion"));
            }
            self.write_text(k, path, depth + 1)?;
            let child_path = format!("{path}[{i}]");
            val_fn(self, v, &child_path, depth + 1)?;
        }
        Ok(())
    }

    pub fn write_i64_map<V>(
        &mut self,
        values: &BTreeMap<i64, V>,
        path: &str,
        depth: usize,
        mut val_fn: impl FnMut(&mut Self, &V, &str, usize) -> Result<(), BindingError>,
    ) -> Result<(), BindingError> {
        Self::check_depth(depth, path)?;
        if values.len() > MAX_LIST_ITEMS / 2 {
            return Err(BindingError::conversion(path, "map exceeds 32768 entries"));
        }
        self.push_slice(&(values.len() as u32).to_le_bytes(), path)?;
        for (i, (k, v)) in values.iter().enumerate() {
            self.write_i64(*k, path, depth + 1)?;
            let child_path = format!("{path}[{i}]");
            val_fn(self, v, &child_path, depth + 1)?;
        }
        Ok(())
    }

    pub fn check_record_depth(path: &str, depth: usize) -> Result<(), BindingError> {
        Self::check_depth(depth, path)
    }
}

pub struct WireReader<'a> {
    remaining: &'a [u8],
}

impl<'a> WireReader<'a> {
    fn take(&mut self, count: usize, path: &str) -> Result<&'a [u8], BindingError> {
        if count > self.remaining.len() {
            return Err(BindingError::conversion(path, "truncated wire frame"));
        }
        let (head, tail) = self.remaining.split_at(count);
        self.remaining = tail;
        Ok(head)
    }

    fn take_array<const N: usize>(&mut self, path: &str) -> Result<[u8; N], BindingError> {
        Ok(self.take(N, path)?.try_into().unwrap())
    }

    pub fn check_depth(depth: usize, path: &str) -> Result<(), BindingError> {
        if depth > MAX_DEPTH {
            return Err(BindingError::conversion(path, format!("maximum nesting depth {MAX_DEPTH} exceeded")));
        }
        Ok(())
    }

    pub fn read_bool(&mut self, path: &str, depth: usize) -> Result<bool, BindingError> {
        Self::check_depth(depth, path)?;
        match self.take_array::<1>(path)?[0] {
            0 => Ok(false),
            1 => Ok(true),
            b => Err(BindingError::conversion(path, format!("invalid boolean byte {b}"))),
        }
    }

    pub fn read_i8(&mut self, path: &str, depth: usize) -> Result<i8, BindingError> {
        Self::check_depth(depth, path)?;
        Ok(i8::from_le_bytes(self.take_array::<1>(path)?))
    }

    pub fn read_u8(&mut self, path: &str, depth: usize) -> Result<u8, BindingError> {
        Self::check_depth(depth, path)?;
        Ok(self.take_array::<1>(path)?[0])
    }

    pub fn read_i16(&mut self, path: &str, depth: usize) -> Result<i16, BindingError> {
        Self::check_depth(depth, path)?;
        Ok(i16::from_le_bytes(self.take_array::<2>(path)?))
    }

    pub fn read_u16(&mut self, path: &str, depth: usize) -> Result<u16, BindingError> {
        Self::check_depth(depth, path)?;
        Ok(u16::from_le_bytes(self.take_array::<2>(path)?))
    }

    pub fn read_i32(&mut self, path: &str, depth: usize) -> Result<i32, BindingError> {
        Self::check_depth(depth, path)?;
        Ok(i32::from_le_bytes(self.take_array::<4>(path)?))
    }

    pub fn read_u32(&mut self, path: &str, depth: usize) -> Result<u32, BindingError> {
        Self::check_depth(depth, path)?;
        Ok(u32::from_le_bytes(self.take_array::<4>(path)?))
    }

    pub fn read_i64(&mut self, path: &str, depth: usize) -> Result<i64, BindingError> {
        Self::check_depth(depth, path)?;
        Ok(i64::from_le_bytes(self.take_array::<8>(path)?))
    }

    pub fn read_u64(&mut self, path: &str, depth: usize) -> Result<u64, BindingError> {
        Self::check_depth(depth, path)?;
        Ok(u64::from_le_bytes(self.take_array::<8>(path)?))
    }

    pub fn read_f32(&mut self, path: &str, depth: usize) -> Result<f32, BindingError> {
        Self::check_depth(depth, path)?;
        let v = f32::from_le_bytes(self.take_array::<4>(path)?);
        if !v.is_finite() {
            return Err(BindingError::conversion(path, "non-finite f32 rejected"));
        }
        Ok(v)
    }

    pub fn read_f64(&mut self, path: &str, depth: usize) -> Result<f64, BindingError> {
        Self::check_depth(depth, path)?;
        let v = f64::from_le_bytes(self.take_array::<8>(path)?);
        if !v.is_finite() {
            return Err(BindingError::conversion(path, "non-finite f64 rejected"));
        }
        Ok(v)
    }

    pub fn read_text(&mut self, path: &str, depth: usize) -> Result<String, BindingError> {
        Self::check_depth(depth, path)?;
        let len = u32::from_le_bytes(self.take_array::<4>(path)?) as usize;
        let raw = self.take(len, path)?;
        std::str::from_utf8(raw)
            .map(str::to_owned)
            .map_err(|_| BindingError::conversion(path, "invalid UTF-8"))
    }

    pub fn read_bytes(&mut self, path: &str, depth: usize) -> Result<Vec<u8>, BindingError> {
        Self::check_depth(depth, path)?;
        let len = u32::from_le_bytes(self.take_array::<4>(path)?) as usize;
        Ok(self.take(len, path)?.to_vec())
    }

    pub fn read_instant(&mut self, path: &str, depth: usize) -> Result<Timestamp, BindingError> {
        Self::check_depth(depth, path)?;
        Timestamp::from_le_bytes(self.take_array::<12>(path)?, path)
    }

    pub fn read_enum(&mut self, max_variants: u32, path: &str, depth: usize) -> Result<u32, BindingError> {
        Self::check_depth(depth, path)?;
        let idx = u32::from_le_bytes(self.take_array::<4>(path)?);
        if idx >= max_variants {
            return Err(BindingError::conversion(path, format!("unknown enum discriminant {idx}")));
        }
        Ok(idx)
    }

    pub fn read_optional<T>(
        &mut self,
        path: &str,
        depth: usize,
        mut item_fn: impl FnMut(&mut Self, &str, usize) -> Result<T, BindingError>,
    ) -> Result<Option<T>, BindingError> {
        Self::check_depth(depth, path)?;
        match self.take_array::<1>(path)?[0] {
            0 => Ok(None),
            1 => item_fn(self, path, depth + 1).map(Some),
            b => Err(BindingError::conversion(path, format!("invalid optional presence tag {b}"))),
        }
    }

    pub fn read_list<T>(
        &mut self,
        path: &str,
        depth: usize,
        mut item_fn: impl FnMut(&mut Self, &str, usize) -> Result<T, BindingError>,
    ) -> Result<Vec<T>, BindingError> {
        Self::check_depth(depth, path)?;
        let count = u32::from_le_bytes(self.take_array::<4>(path)?) as usize;
        if count > MAX_LIST_ITEMS {
            return Err(BindingError::conversion(path, "list count exceeds 65536"));
        }
        let mut out = Vec::with_capacity(count.min(1024));
        for idx in 0..count {
            let child_path = format!("{path}[{idx}]");
            out.push(item_fn(self, &child_path, depth + 1)?);
        }
        Ok(out)
    }

    pub fn read_text_map<V>(
        &mut self,
        path: &str,
        depth: usize,
        mut val_fn: impl FnMut(&mut Self, &str, usize) -> Result<V, BindingError>,
    ) -> Result<BTreeMap<String, V>, BindingError> {
        Self::check_depth(depth, path)?;
        let count = u32::from_le_bytes(self.take_array::<4>(path)?) as usize;
        if count > MAX_LIST_ITEMS / 2 {
            return Err(BindingError::conversion(path, "map count exceeds 32768"));
        }
        let mut out = BTreeMap::new();
        for i in 0..count {
            let key = self.read_text(path, depth + 1)?;
            if !portable_key(&key) || out.last_key_value().is_some_and(|(prev, _)| prev >= &key) {
                return Err(BindingError::conversion(path, "invalid or unsorted string map key"));
            }
            let child_path = format!("{path}[{i}]");
            let val = val_fn(self, &child_path, depth + 1)?;
            out.insert(key, val);
        }
        Ok(out)
    }

    pub fn read_i64_map<V>(
        &mut self,
        path: &str,
        depth: usize,
        mut val_fn: impl FnMut(&mut Self, &str, usize) -> Result<V, BindingError>,
    ) -> Result<BTreeMap<i64, V>, BindingError> {
        Self::check_depth(depth, path)?;
        let count = u32::from_le_bytes(self.take_array::<4>(path)?) as usize;
        if count > MAX_LIST_ITEMS / 2 {
            return Err(BindingError::conversion(path, "map count exceeds 32768"));
        }
        let mut out = BTreeMap::new();
        for i in 0..count {
            let key = self.read_i64(path, depth + 1)?;
            if out.last_key_value().is_some_and(|(prev, _)| *prev >= key) {
                return Err(BindingError::conversion(path, "unsorted or duplicate i64 map key"));
            }
            let child_path = format!("{path}[{i}]");
            let val = val_fn(self, &child_path, depth + 1)?;
            out.insert(key, val);
        }
        Ok(out)
    }
}

pub fn encode_wire(
    writer_fn: impl FnOnce(&mut WireWriter) -> Result<(), BindingError>,
) -> Result<Scalar, BindingError> {
    let mut writer = WireWriter::new();
    writer_fn(&mut writer)?;
    Ok(Scalar::Bytes(writer.bytes))
}

pub fn decode_wire<T>(
    value: Scalar,
    path: &str,
    reader_fn: impl FnOnce(&mut WireReader<'_>) -> Result<T, BindingError>,
) -> Result<T, BindingError> {
    let Scalar::Bytes(raw) = value else {
        return Err(BindingError::conversion(path, "expected byte-backed wire payload"));
    };
    if raw.len() > MAX_WIRE_BYTES {
        return Err(BindingError::conversion(path, "oversized wire payload"));
    }
    let mut reader = WireReader { remaining: raw.as_slice() };
    let decoded = reader_fn(&mut reader)?;
    if !reader.remaining.is_empty() {
        return Err(BindingError::conversion(path, "trailing bytes in wire payload"));
    }
    Ok(decoded)
}

// --- Legacy Phase 2 top-level codecs (preserved verbatim) ---

pub fn encode_optional(value: Option<i64>) -> Scalar {
    Scalar::Bytes(value.map_or_else(Vec::new, |value| value.to_le_bytes().to_vec()))
}

pub fn decode_optional(value: Scalar) -> Result<Option<i64>, BindingError> {
    match value {
        Scalar::Bytes(v) if v.is_empty() => Ok(None),
        Scalar::Bytes(v) => {
            let bytes = <[u8; 8]>::try_from(v).map_err(|_| BindingError::unexpected())?;
            Ok(Some(i64::from_le_bytes(bytes)))
        }
        _ => Err(BindingError::unexpected()),
    }
}

pub fn encode_list(values: Vec<i64>) -> Result<Scalar, BindingError> {
    if values.len() > MAX_LIST_ITEMS {
        return Err(BindingError::unexpected());
    }
    Ok(Scalar::Bytes(values.into_iter().flat_map(i64::to_le_bytes).collect()))
}

pub fn decode_list(value: Scalar) -> Result<Vec<i64>, BindingError> {
    let Scalar::Bytes(bytes) = value else { return Err(BindingError::unexpected()) };
    if bytes.len() % 8 != 0 || bytes.len() > MAX_LIST_ITEMS * 8 {
        return Err(BindingError::unexpected());
    }
    Ok(bytes.as_chunks::<8>().0.iter().copied().map(i64::from_le_bytes).collect())
}

pub fn encode_text_list(values: Vec<String>) -> Result<Scalar, BindingError> {
    if values.len() > MAX_LIST_ITEMS {
        return Err(BindingError::unexpected());
    }
    let mut bytes = Vec::new();
    for value in values {
        if bytes.len() + 4 > MAX_TEXT_LIST_BYTES
            || value.len() > MAX_TEXT_LIST_BYTES - bytes.len() - 4
        {
            return Err(BindingError::unexpected());
        }
        bytes.extend((value.len() as u32).to_le_bytes());
        bytes.extend(value.into_bytes());
    }
    Ok(Scalar::Bytes(bytes))
}

pub fn decode_text_list(value: Scalar) -> Result<Vec<String>, BindingError> {
    let Scalar::Bytes(bytes) = value else { return Err(BindingError::unexpected()) };
    if bytes.len() > MAX_TEXT_LIST_BYTES {
        return Err(BindingError::unexpected());
    }
    let mut remaining = bytes.as_slice();
    let mut values = Vec::new();
    while !remaining.is_empty() {
        let (length, rest) = remaining.split_first_chunk::<4>().ok_or_else(BindingError::unexpected)?;
        let size = u32::from_le_bytes(*length) as usize;
        if size > rest.len() || values.len() == MAX_LIST_ITEMS {
            return Err(BindingError::unexpected());
        }
        let (item, next) = rest.split_at(size);
        values.push(std::str::from_utf8(item).map_err(|_| BindingError::unexpected())?.to_owned());
        remaining = next;
    }
    Ok(values)
}

pub fn encode_optional_text(value: Option<String>) -> Result<Scalar, BindingError> {
    encode_text_list(value.into_iter().collect())
}

pub fn decode_optional_text(value: Scalar) -> Result<Option<String>, BindingError> {
    let mut values = decode_text_list(value)?;
    if values.len() > 1 {
        return Err(BindingError::unexpected());
    }
    Ok(values.pop())
}

type TextMap = BTreeMap<String, String>;

fn portable_key(key: &str) -> bool {
    !key.parse::<i64>().is_ok_and(|n| n.to_string() == key)
}

pub fn encode_text_map(values: TextMap) -> Result<Scalar, BindingError> {
    if values.len() > 32768 || !values.keys().all(|key| portable_key(key)) {
        return Err(BindingError::unexpected());
    }
    encode_text_list(values.into_iter().flat_map(|(k, v)| [k, v]).collect())
}

pub fn decode_text_map(value: Scalar) -> Result<TextMap, BindingError> {
    let mut frames = decode_text_list(value)?.into_iter();
    let mut out = TextMap::new();
    while let Some(key) = frames.next() {
        if !portable_key(&key) || out.last_key_value().is_some_and(|(prev, _)| prev >= &key) {
            return Err(BindingError::unexpected());
        }
        out.insert(key, frames.next().ok_or_else(BindingError::unexpected)?);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn optional_text_rejects_invalid_frames() {
        for bytes in [vec![1], vec![1, 0, 0, 0, 255], vec![0; 8], vec![0; 524289]] {
            assert!(decode_optional_text(Scalar::Bytes(bytes)).is_err());
        }
        assert!(decode_optional_text(Scalar::Text(String::new())).is_err());
        assert!(encode_optional_text(Some("x".repeat(524285))).is_err());
    }

    #[test]
    fn malformed_text_maps() {
        for frames in [vec!["x"], vec!["x", "", "x", ""], vec!["z", "", "a", ""], vec!["-1", ""]] {
            let values = frames.into_iter().map(String::from).collect();
            assert!(decode_text_map(encode_text_list(values).unwrap()).is_err());
        }
        assert!(encode_text_map(TextMap::from([("0".into(), "x".into())])).is_err());
    }

    #[test]
    fn extended_primitives_and_recursive_wire_codecs() {
        assert_eq!(decode_u64(encode_u64(u64::MAX), "$"), Ok(u64::MAX));
        assert!(decode_u8(Scalar::I64(256), "$.age").unwrap_err().message.contains("$.age"));
        assert!(encode_f64(f64::NAN, "$.score").is_err());
        assert!(encode_f32(f32::INFINITY, "$.ratio").is_err());
        assert!(decode_f32(Scalar::F64(1e300), "$.ratio").is_err());

        for raw in [0.1, f64::MIN_POSITIVE] {
            assert!(decode_f32(Scalar::F64(raw), "$.ratio").is_err());
        }
        assert_eq!(decode_f32(Scalar::F64(1.25), "$"), Ok(1.25));
        let pre_epoch = Timestamp::from_micros(-750_000);
        assert_eq!(pre_epoch, Timestamp { seconds: -1, nanos: 250_000_000 });
        let sys: SystemTime = pre_epoch.try_into().unwrap();
        assert_eq!(Timestamp::try_from(sys).unwrap(), pre_epoch);
        assert_eq!(decode_instant(encode_instant(pre_epoch, "$").unwrap(), "$"), Ok(pre_epoch));

        let nested: BTreeMap<i64, Vec<Option<u16>>> = BTreeMap::from([
            (-5, vec![None, Some(0), Some(u16::MAX)]),
            (42, vec![]),
        ]);
        let encoded = encode_wire(|w| {
            w.write_i64_map(&nested, "$", 0, |w, list, p, d| {
                w.write_list(list, p, d, |w, opt, p, d| {
                    w.write_optional(opt, p, d, |w, val, p, d| w.write_u16(*val, p, d))
                })
            })
        })
        .unwrap();
        let decoded = decode_wire(encoded, "$", |r| {
            r.read_i64_map("$", 0, |r, p, d| {
                r.read_list(p, d, |r, p, d| {
                    r.read_optional(p, d, |r, p, d| r.read_u16(p, d))
                })
            })
        })
        .unwrap();
        assert_eq!(decoded, nested);
    }
}
