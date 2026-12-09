use larp_hle::modules::{
    storage::{IID_2026, PROVIDER, SpaceInfo},
    xasync::{AsyncBlock, E_ABORT, XAsyncGetStatus},
    xgameruntime::{HRESULT, Object, QueryApiImpl, S_OK},
};
use larp_hle::runtime::{Title, set_title};
use std::ffi::c_void;
use std::path::{Path, PathBuf};
use std::ptr::{null, null_mut};

#[repr(C)]
struct StorageMethods {
    preceding_slots: [*const (); 5],
    get_space: unsafe extern "system" fn(*const Object, *mut SpaceInfo) -> HRESULT,
    prompt: unsafe extern "system" fn(*const Object, u64, *mut AsyncBlock) -> HRESULT,
    result: unsafe extern "system" fn(*const Object, *mut AsyncBlock) -> HRESULT,
}

fn initialize(directory: &Path, quota_mb: u64) {
    let mut title = Title::from_manifest(&format!(
        "<Game><PersistentLocalStorage><SizeMB>{quota_mb}</SizeMB></PersistentLocalStorage></Game>"
    ));
    assert_eq!(title.storage_bytes, quota_mb << 20);
    directory.clone_into(&mut title.storage);
    set_title(title);
}

fn read_space(object: *const Object, methods: &StorageMethods) -> SpaceInfo {
    let mut out = std::mem::MaybeUninit::uninit();
    // The runtime provides this method at slot 0x28 and writes SpaceInfo on S_OK.
    assert_eq!(
        unsafe { (methods.get_space)(object, out.as_mut_ptr()) },
        S_OK
    );
    unsafe { out.assume_init() }
}

fn check(object: *const Object, methods: &StorageMethods, bytes: u64, expected: HRESULT) {
    let mut block = AsyncBlock {
        queue: null(),
        context: null_mut(),
        callback: None,
        internal: [0; 4],
    };
    // The runtime provides these methods at slots 0x30 and 0x38.
    let start = unsafe { (methods.prompt)(object, bytes, &mut block) };
    let completion = XAsyncGetStatus(&mut block, true);
    let result = unsafe { (methods.result)(object, &mut block) };
    println!(
        "request={bytes} start={:08x} completion={:08x} result={:08x}",
        start as u32, completion as u32, result as u32,
    );
    assert_eq!(start, S_OK);
    assert_eq!(completion, expected);
    assert_eq!(result, expected);
}

fn main() {
    let mut args = std::env::args_os().skip(1);
    let directory = PathBuf::from(args.next().expect("existing empty fixture directory"));
    let quota_mb = args
        .next()
        .expect("synthetic quota in MiB")
        .into_string()
        .unwrap()
        .parse()
        .unwrap();
    let expect_fixed = args.next().is_some_and(|arg| arg == "--expect-fixed");
    assert!(std::fs::read_dir(&directory).unwrap().next().is_none());

    let mut raw: *mut c_void = null_mut();
    assert_eq!(QueryApiImpl(&PROVIDER, &IID_2026, &mut raw), S_OK);
    assert!(!raw.is_null());
    let object = raw.cast::<Object>().cast_const();
    // Object's first field is the persistent storage method table.
    let methods = unsafe { &**raw.cast::<*const StorageMethods>() };

    initialize(&directory, quota_mb);
    let host_limited = read_space(object, methods);
    println!("host-limited {host_limited:?}");
    assert!(host_limited.available_free >= 1 << 20);
    assert!(host_limited.available_free < host_limited.total_free / 3);
    assert_eq!(host_limited.used, 0);
    check(object, methods, 1 << 20, S_OK);
    let above_host = host_limited.total_free / 2;
    check(
        object,
        methods,
        above_host,
        if expect_fixed { E_ABORT } else { S_OK },
    );
    check(object, methods, host_limited.total_free + 1, E_ABORT);

    initialize(&directory, 1);
    let quota_limited = read_space(object, methods);
    println!("quota-limited {quota_limited:?}");
    assert_eq!(quota_limited.available_free, 1 << 20);
    assert_eq!(quota_limited.total_free, 1 << 20);
    check(object, methods, 1 << 20, S_OK);
    check(object, methods, (1 << 20) + 1, E_ABORT);
}
