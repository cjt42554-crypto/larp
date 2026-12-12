// Appended only to the disposable audio-tests copy of xma.rs.
thread_local! {
    static PRE_PCM: std::cell::RefCell<Vec<u32>> = const { std::cell::RefCell::new(Vec::new()) };
}

/// Returns the last frame's pre-quantization samples for the observed thread.
pub fn take_overlap_pcm_probe() -> Vec<u32> {
    PRE_PCM.with(|stored| core::mem::take(&mut *stored.borrow_mut()))
}
