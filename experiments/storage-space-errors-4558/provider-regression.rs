#[cfg(test)]
mod prompt_capacity_probe {
    use super::*;
    use super::super::xgameruntime::QueryApiImpl;
    use std::ffi::c_void;
    use std::os::windows::ffi::OsStrExt;
    use std::os::windows::fs::OpenOptionsExt;
    use std::ptr::{null, null_mut};
    use windows_sys::Win32::Storage::FileSystem::{FILE_FLAG_BACKUP_SEMANTICS, GetDiskFreeSpaceExW};

    #[repr(C)]
    struct StorageMethods {
        earlier_slots: [*const (); 5],
        get_space: unsafe extern "system" fn(This, *mut SpaceInfo) -> HRESULT,
        prompt: unsafe extern "system" fn(This, u64, *mut AsyncBlock) -> HRESULT,
        result: unsafe extern "system" fn(This, *mut AsyncBlock) -> HRESULT,
    }

    struct Fixture {
        dir: PathBuf,
        original_title: runtime::Title,
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            runtime::set_title(self.original_title.clone());
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    fn set_storage(dir: &Path, quota: u64) {
        runtime::set_title(runtime::Title {
            storage: dir.to_owned(),
            storage_bytes: quota,
            ..Default::default()
        });
    }

    fn host_volume(dir: &Path) -> (u64, u64) {
        let wide: Vec<u16> = dir.as_os_str().encode_wide().chain([0]).collect();
        let (mut writable, mut total) = (0, 0);
        // SAFETY: the path is NUL terminated and both output variables are valid.
        let ok = unsafe { GetDiskFreeSpaceExW(wide.as_ptr(), &mut writable, &mut total, null_mut()) };
        assert_ne!(ok, 0, "temp volume query failed");
        (writable, total)
    }

    fn empty_space() -> SpaceInfo {
        SpaceInfo { available_free: 31, total_free: 32, used: 33, total: 34 }
    }

    fn query(methods: &StorageMethods, object: This) -> (HRESULT, SpaceInfo) {
        let mut info = empty_space();
        // SAFETY: QueryApiImpl returned a static storage object and the buffer holds SpaceInfo.
        let status = unsafe { (methods.get_space)(object, &mut info) };
        (status, info)
    }

    fn prompt(methods: &StorageMethods, object: This, case: &str, bytes: u64, expected: HRESULT) {
        let mut block = AsyncBlock {
            queue: null(), context: null_mut(), callback: None, internal: [0; 4],
        };
        // SAFETY: the storage object and AsyncBlock outlive all three calls.
        let start = unsafe { (methods.prompt)(object, bytes, &mut block) };
        let completion = xasync::XAsyncGetStatus(&mut block, true);
        let result = unsafe { (methods.result)(object, &mut block) };
        println!(
            "PROMPT {case} bytes={bytes} start={:08x} completion={:08x} result={:08x}",
            start as u32, completion as u32, result as u32,
        );
        assert_eq!((start, completion, result), (S_OK, expected, expected), "{case}");
    }

    #[test]
    fn storage_provider_preserves_usage_errors_and_writable_boundary() {
        const MIB: u64 = 1024 * 1024;
        let dir = std::env::temp_dir().join(format!("larp-pls-provider-{}", std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        let fixture = Fixture { dir, original_title: runtime::title() };
        let slot = fixture.dir.join("slot");
        std::fs::create_dir(&slot).unwrap();
        std::fs::write(fixture.dir.join("index"), [1; 39]).unwrap();
        std::fs::write(slot.join("save"), [2; 61]).unwrap();

        let mut raw: *mut c_void = null_mut();
        assert_eq!(QueryApiImpl(&PROVIDER, &IID_2026, &mut raw), S_OK);
        assert!(!raw.is_null());
        let object = raw.cast::<Object>().cast_const();
        // SAFETY: Object's first field points at the corresponding static method table.
        let methods = unsafe { &**raw.cast::<*const StorageMethods>() };

        set_storage(&fixture.dir, MIB);
        let (status, info) = query(methods, object);
        println!("QUERY quota-limited status={:08x} {info:?}", status as u32);
        assert_eq!(status, S_OK);
        assert_eq!((info.used, info.total, info.total_free, info.available_free), (100, MIB, MIB - 100, MIB - 100));
        prompt(methods, object, "quota-boundary", MIB - 100, S_OK);
        prompt(methods, object, "over-quota", MIB - 99, E_ABORT);

        // An exclusive read handle leaves the root accessible but the nested usage unreadable.
        let exclusive = std::fs::OpenOptions::new().read(true).share_mode(0)
            .custom_flags(FILE_FLAG_BACKUP_SEMANTICS).open(&slot).unwrap();
        let (error_path, error) = used_bytes(&fixture.dir).unwrap_err();
        assert_eq!(error_path, slot);
        println!("USAGE unreadable-directory win32={:?}", error.raw_os_error());
        let (status, unchanged) = query(methods, object);
        println!("QUERY unreadable-directory status={:08x} unchanged={}", status as u32, unchanged == empty_space());
        assert_eq!((status, unchanged), (E_FAIL, empty_space()));
        // SAFETY: the valid static object accepts null and returns an argument error.
        assert_eq!(unsafe { (methods.get_space)(object, null_mut()) }, xasync::E_INVALIDARG);
        prompt(methods, object, "unreadable-usage-even-for-zero", 0, E_FAIL);
        drop(exclusive);

        set_storage(&fixture.dir.join("missing"), MIB);
        let (status, unchanged) = query(methods, object);
        println!("QUERY missing-root status={:08x} unchanged={}", status as u32, unchanged == empty_space());
        assert_eq!((status, unchanged), (E_FAIL, empty_space()));
        prompt(methods, object, "missing-root", 1, E_FAIL);

        // Choose a request past the whole real volume, below the synthetic title quota.
        // This avoids races from unrelated fluctuations in and around free blocks.
        let (os_free, capacity) = host_volume(&fixture.dir);
        assert!(os_free >= MIB);
        let host_limited = capacity.checked_add(1).unwrap();
        let quota = host_limited.checked_add(MIB).unwrap();
        set_storage(&fixture.dir, quota);
        let (status, info) = query(methods, object);
        println!("QUERY host-limited status={:08x} {info:?} os_available={os_free} os_capacity={capacity}", status as u32);
        assert_eq!(status, S_OK);
        assert_eq!((info.used, info.total, info.total_free), (100, quota, quota - 100));
        assert!(info.available_free <= capacity && capacity < info.total_free);
        assert!(info.available_free.abs_diff(os_free) <= 64 * MIB);
        prompt(methods, object, "host-has-small-request", MIB, S_OK);
        prompt(methods, object, "host-cannot-fit-despite-quota", host_limited, E_ABORT);
    }
}
