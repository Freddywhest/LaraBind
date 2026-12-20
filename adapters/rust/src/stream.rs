//! Bounded synchronous pulls. Dropping the owner releases the underlying reader.
use std::io::{self, Read};

pub fn frame(item: Option<&[u8]>) -> io::Result<Vec<u8>> {
    let Some(data) = item else {
        return Ok(vec![0]);
    };
    if data.len() > 65536 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let mut frame = Vec::with_capacity(data.len() + 1);
    frame.push(1);
    frame.extend_from_slice(data);
    Ok(frame)
}

pub fn pull(reader: &mut impl Read) -> io::Result<Vec<u8>> {
    let mut frame = vec![0; 65537];
    let count = reader.read(&mut frame[1..])?;
    if count > 65536 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    frame[0] = u8::from(count != 0);
    frame.truncate(count + 1);
    Ok(frame)
}

#[test]
fn frames() {
    assert_eq!(frame(Some(&[])).unwrap(), [1]);
    assert_eq!(frame(None).unwrap(), [0]);
    assert!(frame(Some(&vec![0; 65537])).is_err());
    let mut input = io::repeat(3).take(65537);
    assert_eq!(pull(&mut input).unwrap().len(), 65537);
    assert_eq!(pull(&mut input).unwrap(), [1, 3]);
    assert_eq!(pull(&mut input).unwrap(), [0]);
}

use crate::{
    Call,
    binding::{BindingError, Scalar},
};
use std::time::Instant;

/// A synchronous consumer. Each visit finishes before another pull starts.
pub struct Budget {
    pub bytes: usize,
    pub items: usize,
    pub deadline: Option<Instant>,
}

struct Reader<'a, 'b> {
    call: &'a Call<'b>,
    close: u64,
    token: Option<Scalar>,
}

impl Reader<'_, '_> {
    fn finish(&mut self) -> Result<(), BindingError> {
        if let Some(token) = self.token.take() {
            self.call.request(self.close, &[token])?;
        }
        Ok(())
    }
}

impl Drop for Reader<'_, '_> {
    fn drop(&mut self) {
        let _ = self.finish();
    }
}

pub fn consume(
    call: &Call<'_>,
    [open, pull, close]: [u64; 3],
    args: &[Scalar],
    mut budget: Budget,
    mut visit: impl FnMut(&[u8]) -> Result<(), BindingError>,
) -> Result<(), BindingError> {
    let deadline = budget.deadline;
    let check = || {
        if deadline.is_some_and(|end| Instant::now() >= end) {
            Err(BindingError::conversion("stream", "deadline exceeded"))
        } else {
            Ok(())
        }
    };
    check()?;
    let token = call.request(open, args)?;
    if !matches!(token, Scalar::Handle(1..)) {
        return Err(BindingError::unexpected());
    }
    let mut reader = Reader {
        call,
        close,
        token: Some(token.clone()),
    };
    loop {
        check()?;
        let Scalar::Bytes(frame) = call.request(pull, std::slice::from_ref(&token))? else {
            return Err(BindingError::unexpected());
        };
        check()?;
        match frame.as_slice() {
            [0] => return reader.finish(),
            [1, data @ ..] if data.len() <= 65_536 => {
                if data.len() > budget.bytes || budget.items == 0 {
                    return Err(BindingError::conversion("stream", "limit exceeded"));
                }
                budget.bytes -= data.len();
                budget.items -= 1;
                visit(data)?;
            }
            _ => return Err(BindingError::unexpected()),
        }
    }
}
