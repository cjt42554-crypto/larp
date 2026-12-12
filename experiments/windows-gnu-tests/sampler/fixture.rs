// SPDX-License-Identifier: GPL-3.0-or-later
//! Replays the sampler-list code in a fresh directory without loading a GPU.
#![allow(dead_code)]

extern crate self as tracing;

#[macro_export]
macro_rules! debug {
    (error = %$error:expr, $message:literal) => {
        eprintln!("{}: {}", $message, $error)
    };
    ($($tokens:tt)*) => {{}};
}

#[macro_export]
macro_rules! warn {
    (error = %$error:expr, $message:literal) => {
        eprintln!("{}: {}", $message, $error)
    };
    ($($tokens:tt)*) => {{}}
}

mod pipeline {
    mod blobs {
        pub(super) fn dir() -> Option<std::path::PathBuf> {
            None
        }
    }
    pub mod samplers {
        include!("samplers-contract.rs");
        pub mod list;
    }
}

#[cfg(not(test))]
mod process {
    use std::fs::{File, OpenOptions, TryLockError};
    use std::io::{BufRead, BufReader, Write};
    use std::path::Path;
    use std::process::{Command, Stdio};

    use crate::pipeline::samplers::{Words, list};

    fn sampler(index: u32) -> Words {
        [0x15, 3, 3, 3, 0, 1, 1, 0, index, 0x4140_0000]
    }

    pub fn child(path: &Path) {
        let probe = File::open(path).unwrap();
        assert!(matches!(probe.try_lock_shared(), Err(TryLockError::WouldBlock)));
        drop(probe);
        println!("writer_locked");
        std::io::stdout().flush().unwrap();
        let samplers = list::fixture_read(path);
        assert_eq!(samplers, (0..=200).map(sampler).collect::<Vec<_>>());
        println!("reader_count=201");
    }

    pub fn run() {
        let folder = std::env::current_dir().unwrap()
            .join(format!("handoff-{}", std::process::id()));
        std::fs::create_dir(&folder).unwrap();
        let path = folder.join("static-samplers.txt");
        let mut owner = OpenOptions::new().read(true).write(true).create_new(true).open(&path).unwrap();
        owner.lock().unwrap();
        let mut child = Command::new(std::env::current_exe().unwrap())
            .arg(&path).stdout(Stdio::piped()).spawn().unwrap();
        let mut reader = BufReader::new(child.stdout.take().unwrap());
        let mut ready = String::new();
        reader.read_line(&mut ready).unwrap();
        assert_eq!(ready.trim(), "writer_locked");
        let text: String = (0..=200).map(|n| list::fixture_line(&sampler(n)) + "\n").collect();
        list::fixture_append_locked(&mut owner, &text).unwrap();
        let unlock = owner.unlock().err().map_or(0, |e| e.raw_os_error().unwrap_or(-1));
        assert!(matches!(unlock, 0 | 33));
        drop(owner);
        let mut result = String::new();
        reader.read_line(&mut result).unwrap();
        assert_eq!(result.trim(), "reader_count=201");
        assert!(child.wait().unwrap().success());
        println!("two_process\twriter_locked\tunlock_os_error={unlock}\t{}", result.trim());
        std::fs::remove_file(path).unwrap();
        std::fs::remove_dir(folder).unwrap();
    }
}

#[cfg(all(windows, not(test)))]
mod windows {
    use std::fs::{File, OpenOptions, TryLockError};
    use std::io::{Read, Write};
    use std::os::windows::io::{AsRawHandle, RawHandle};
    use std::{sync::mpsc::sync_channel, thread};

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn UnlockFile(file: RawHandle, offset_low: u32, offset_high: u32, low: u32, high: u32) -> i32;
    }

    fn unlock_once(file: &File) -> i32 {
        // SAFETY: The owning handle is live and the range matches Rust 1.100.1's File lock.
        if unsafe { UnlockFile(file.as_raw_handle(), 0, 0, u32::MAX, u32::MAX) } != 0 {
            0
        } else {
            std::io::Error::last_os_error().raw_os_error().unwrap()
        }
    }

    pub fn run() {
        for append in [false, true] {
            for competing_reader in [false, true] {
                trial(append, competing_reader);
            }
        }
    }

    fn trial(append: bool, competing_reader: bool) {
        let path = std::env::current_dir().unwrap().join(
            format!("unlock-{}-{append}-{competing_reader}.txt", std::process::id())
        );
        let mut owner = OpenOptions::new().read(true).write(!append).append(append)
            .create_new(true).open(&path).unwrap();
        owner.write_all(b"init\n").unwrap();
        owner.lock().unwrap();
        let (blocked, can_unlock) = sync_channel(0);
        let (acquired, can_repeat) = sync_channel(0);
        let (repeat_done, can_read) = sync_channel(0);
        thread::scope(|scope| {
            let reader = competing_reader.then(|| {
                let path = &path;
                scope.spawn(move || {
                    let mut file = File::open(path).unwrap();
                    assert!(matches!(file.try_lock_shared(), Err(TryLockError::WouldBlock)));
                    blocked.send(()).unwrap();
                    file.lock_shared().unwrap();
                    acquired.send(()).unwrap();
                    can_read.recv().unwrap();
                    let mut text = String::new();
                    file.read_to_string(&mut text).unwrap();
                    text
                })
            });
            if competing_reader {
                can_unlock.recv().unwrap();
            }
            owner.write_all(b"next\n").unwrap();
            let first = unlock_once(&owner);
            assert_eq!(first, 0);
            if competing_reader {
                can_repeat.recv().unwrap();
            }
            let second = unlock_once(&owner);
            assert!(matches!(second, 33 | 158), "unexpected second UnlockFile result {second}");
            println!("raw_unlock\tappend={append}\treader={competing_reader}\tfirst={first}\tsecond={second}");
            if let Some(reader) = reader {
                repeat_done.send(()).unwrap();
                assert_eq!(reader.join().unwrap(), "init\nnext\n");
            }
        });
        drop(owner);
        std::fs::remove_file(path).unwrap();
    }
}

#[cfg(not(test))]
fn main() {
    match std::env::args_os().nth(1) {
        #[cfg(windows)]
        Some(arg) if arg == "--raw-unlock" => windows::run(),
        Some(path) => process::child(std::path::Path::new(&path)),
        None => process::run(),
    }
}
