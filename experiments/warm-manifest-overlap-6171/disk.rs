/// A missed manifest can still find the disk blob after describing the same pipeline.
#[test]
fn the_disk_lookup_is_independent_of_a_warm_manifest_miss() {
    use super::super::{make, manifest};
    use std::cell::Cell;
    for scope in ["native-layout", "wine-layout"] {
        let scratch = Scratch::new();
        let open = || {
            if scope == "native-layout" {
                disk(&scratch.0, A)
            } else {
                Store::new(&scratch.0, Scope::Wine { pix: false, vkd3d: None }, CAP)
            }
        };
        let driver = Driver::default();
        let first = open();
        assert!(!driver.request(&first, BLOB_A, true));
        driver.assert_calls(&[Call::Compiled]);
        await_persistence(&first, BLOB_A);
        let first_file = fs::read(entry(&first)).unwrap();
        drop(first);
        for (key, a, b) in [
            ("LARP_ALIAS_SHARE", "0", "1"),
            ("LARP_ARENA_KEEP", "0", "256"),
            ("LARP_FG_MIDFRAME", "0", "1"),
            ("LARP_KEPT_MIPS_MB", "64", "128"),
            ("LARP_PRELOAD", "0", "1"),
            ("LARP_UNCLASSIFIED_CONTROL", "0", "1"),
        ] {
            let store = open();
            assert!(store.on_disk(PSO));
            let pending = make::Pending::new(Vec::new(), None);
            let warming = pending.needs_blob_only(false);
            assert!(warming);
            let listed = manifest::tests::test_lookup(key, a, b, PSO);
            let decision = manifest::warm_decision(
                manifest::Mode::On, warming, listed, listed && store.on_disk(PSO),
            );
            let skip = decision == manifest::Warm::Skip;
            let described = Cell::new(false);
            let made = make::warm_or_make(
                skip,
                || {
                    described.set(true);
                    let passed = driver.request(&store, BLOB_A, warming);
                    assert!(passed);
                    (None::<()>, passed)
                },
                || pending.release_if_unasked(false),
                || panic!("unexpected resident request"),
            );
            assert_eq!(listed, skip);
            assert_ne!(described.get(), listed);
            assert_eq!(made, None);
            driver.assert_calls(&[]);
            assert_eq!(fs::read(entry(&store)).unwrap(), first_file);
            let resident = make::Pending::new(Vec::new(), None);
            assert!(!driver.request(&store, BLOB_A, resident.needs_blob_only(true)));
            driver.assert_calls(&[Call::Accepted(BLOB_A)]);
            assert!(!resident.release_if_unasked(true));
            println!("\nDISK\t{scope}\t{key}\t{listed}\t{}\t0\t1", described.get());
        }
    }
}
