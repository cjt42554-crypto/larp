use std::cell::{Cell, RefCell};

thread_local! {
    static MOVED: Cell<usize> = const { Cell::new(0) };
    static SEQ: Cell<usize> = const { Cell::new(0) };
    static FINISHED: RefCell<Vec<([u8; 32], usize)>> = const { RefCell::new(Vec::new()) };
}

pub(super) fn start() {
    MOVED.set(0);
}

pub(super) fn moved() {
    MOVED.set(MOVED.get() + 1);
}

pub(super) fn finished(bytes: &[u8]) {
    if std::env::var_os("HOIST_SUITE_CAPTURE").is_some() {
        let digest = *blake3::hash(bytes).as_bytes();
        FINISHED.with(|finished| finished.borrow_mut().push((digest, MOVED.get())));
    }
}

pub(super) fn returned(bytes: &[u8]) {
    let Some(output) = std::env::var_os("HOIST_SUITE_CAPTURE") else {
        return;
    };
    let digest = *blake3::hash(bytes).as_bytes();
    let (moved, finishes) = FINISHED.with(|finished| {
        let mut finished = finished.borrow_mut();
        let matched = finished
            .iter()
            .rev()
            .find(|row| row.0 == digest)
            .expect("matching shader finish");
        let stats = (matched.1, finished.len());
        finished.clear();
        stats
    });
    let index = SEQ.replace(SEQ.get() + 1);
    let dir = std::path::PathBuf::from(output);
    std::fs::write(dir.join(format!("{index:03}.dxil")), bytes).expect("save existing test shader");
    println!(
        "HOIST_SUITE\t{index}\t{}\t{}\t{moved}\t{finishes}",
        super::shader_opt(),
        bytes.len()
    );
}
