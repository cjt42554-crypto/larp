pub(super) struct Memory {
    pub rss: usize,
    pub peak: usize,
    pub threads: usize,
}

#[cfg(target_os = "linux")]
pub(super) fn cpu_ns() -> u64 {
    let mut time = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    // SAFETY: `time` is writable and the clock describes this process.
    let result = unsafe { libc::clock_gettime(libc::CLOCK_PROCESS_CPUTIME_ID, &mut time) };
    assert_eq!(result, 0);
    time.tv_sec as u64 * 1_000_000_000 + time.tv_nsec as u64
}

#[cfg(target_os = "linux")]
pub(super) fn memory() -> Memory {
    let status = std::fs::read_to_string("/proc/self/status").expect("/proc/self/status");
    let read = |label| {
        status
            .lines()
            .find_map(|line| line.strip_prefix(label))
            .and_then(|line| line.split_ascii_whitespace().next())
            .and_then(|field| field.parse::<usize>().ok())
            .unwrap()
    };
    Memory {
        rss: 1024 * read("VmRSS:"),
        peak: 1024 * read("VmHWM:"),
        threads: read("Threads:"),
    }
}

#[cfg(windows)]
pub(super) fn cpu_ns() -> u64 {
    use windows_sys::Win32::Foundation::FILETIME;
    use windows_sys::Win32::System::Threading::{GetCurrentProcess, GetProcessTimes};
    let mut create = FILETIME::default();
    let mut exit = FILETIME::default();
    let mut kernel = FILETIME::default();
    let mut user = FILETIME::default();
    // SAFETY: The pseudo-handle denotes this process and each output is valid.
    let result = unsafe {
        GetProcessTimes(
            GetCurrentProcess(),
            &mut create,
            &mut exit,
            &mut kernel,
            &mut user,
        )
    };
    assert_ne!(result, 0);
    let ticks =
        |time: FILETIME| (u64::from(time.dwHighDateTime) << 32) | u64::from(time.dwLowDateTime);
    (ticks(kernel) + ticks(user)) * 100
}

#[cfg(windows)]
fn thread_count() -> usize {
    use windows_sys::Win32::Foundation::{CloseHandle, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::System::Diagnostics::ToolHelp::{
        CreateToolhelp32Snapshot, TH32CS_SNAPTHREAD, THREADENTRY32, Thread32First, Thread32Next,
    };
    let pid = std::process::id();
    let mut row = THREADENTRY32::default();
    row.dwSize = std::mem::size_of_val(&row) as u32;
    // SAFETY: No process handle is passed. The snapshot is read synchronously
    // into a live THREADENTRY32 and closed once when enumeration ends.
    unsafe {
        let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        assert_ne!(snapshot, INVALID_HANDLE_VALUE);
        let mut has_entry = Thread32First(snapshot, &mut row);
        let mut total = 0;
        while has_entry != 0 {
            total += usize::from(row.th32OwnerProcessID == pid);
            has_entry = Thread32Next(snapshot, &mut row);
        }
        assert_ne!(CloseHandle(snapshot), 0);
        assert_ne!(total, 0);
        total
    }
}

#[cfg(windows)]
pub(super) fn memory() -> Memory {
    use windows_sys::Win32::System::ProcessStatus::{
        K32GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS,
    };
    use windows_sys::Win32::System::Threading::GetCurrentProcess;
    let mut info = PROCESS_MEMORY_COUNTERS::default();
    let size = std::mem::size_of_val(&info) as u32;
    info.cb = size;
    // SAFETY: The pseudo-handle denotes this process and the buffer is valid.
    let result = unsafe { K32GetProcessMemoryInfo(GetCurrentProcess(), &mut info, size) };
    assert_ne!(result, 0);
    Memory {
        rss: info.WorkingSetSize,
        peak: info.PeakWorkingSetSize,
        threads: thread_count(),
    }
}

#[cfg(not(any(windows, target_os = "linux")))]
compile_error!("The process metrics support Linux and Windows");
