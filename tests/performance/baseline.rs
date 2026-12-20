// Standalone comparison program, outside LaraBind runtime and deployment.
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::time::{Duration, Instant};

#[inline(never)]
fn echo(input: Vec<u8>) -> Vec<u8> {
    std::hint::black_box(input)
}

#[inline(never)]
fn invert(mut input: Vec<u8>) -> Vec<u8> {
    for byte in &mut input {
        *byte = !*byte;
    }
    std::hint::black_box(input)
}

fn respond(mut socket: TcpStream, operation: fn(Vec<u8>) -> Vec<u8>) -> io::Result<()> {
    socket.set_read_timeout(Some(Duration::from_secs(5)))?;
    socket.set_write_timeout(Some(Duration::from_secs(5)))?;
    let mut reader = BufReader::new(&socket);
    let mut length = false;
    for _ in 0..32 {
        let mut line = String::new();
        if reader.by_ref().take(4096).read_line(&mut line)? == 0 {
            return Ok(());
        }
        if line.eq_ignore_ascii_case("Content-Length: 65536\r\n") {
            length = true;
        }
        if line == "\r\n" && length {
            let mut block = vec![0; 65536];
            reader.read_exact(&mut block)?;
            socket.write_all(
                b"HTTP/1.1 200 OK\r\nContent-Length: 65536\r\nConnection: close\r\n\r\n",
            )?;
            socket.write_all(&operation(block))?;
            break;
        }
    }
    Ok(())
}

fn main() -> io::Result<()> {
    let transform = std::env::var("BENCH_WORKLOAD").as_deref() == Ok("invert");
    let operation = if transform { invert } else { echo };
    let iterations = if transform { 16 } else { 4096 };
    if std::env::args().len() == 1 {
        let mut samples = Vec::new();
        let block = [b'a', 0, b'b', 255].repeat(16384);
        let mut output = block.clone();
        if transform {
            assert_eq!(operation(vec![0, 255]), [255, 0]);
        }
        for i in -50..1000 {
            let start = Instant::now();
            for _ in 0..iterations {
                output = operation(output);
            }
            let elapsed = start.elapsed().as_nanos();
            assert_eq!(block, output);
            if i >= 0 {
                samples.push(elapsed);
            }
        }
        samples.sort();
        for index in [499, 949, 989] {
            print!("{} ", samples[index] as f64 / iterations as f64);
        }
        return Ok(());
    }
    let listener = TcpListener::bind("127.0.0.1:0")?;
    println!("{}", listener.local_addr()?);
    for socket in listener.incoming() {
        respond(socket?, operation)?;
    }
    Ok(())
}
