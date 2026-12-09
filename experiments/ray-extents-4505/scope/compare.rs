use super::*;

#[test]
fn cache_extent_source_delta() {
    use std::collections::BTreeSet;
    let tables: [(&str, Vec<u64>); 12] = [
        ("TABLE", TABLE.iter().map(|e| e.0).collect()),
        ("WHOLE", WHOLE.iter().map(|e| e.0).collect()),
        ("OWN_BARRIERS", OWN_BARRIERS.iter().map(|e| e.0).collect()),
        ("IDLE_LDS_READS", IDLE_LDS_READS.to_vec()),
        ("ALIKE", ALIKE.to_vec()),
        ("HALF_WAVE_LDS", HALF_WAVE_LDS.to_vec()),
        ("BATCHED_LANE_READS", BATCHED_LANE_READS.to_vec()),
        ("COUNTED_VIEWS", COUNTED_VIEWS.to_vec()),
        ("CHOSEN_SAMPLERS", CHOSEN_SAMPLERS.to_vec()),
        ("ORDERED_VIEWS", ORDERED_VIEWS.to_vec()),
        ("EXCHANGED_ADDS", EXCHANGED_ADDS.to_vec()),
        ("STRIPPED_GONE", STRIPPED_GONE.to_vec()),
    ];

    let sites: BTreeSet<u64> = [0xf607_780a_a8e5_02d0, 0x0873_f80d_d84a_3c5c, 0x32ed_072b_9f84_5048, 0x36f0_4a4e_d0ad_1d9b, 0x3592_426e_3e91_42d8, 0xb58e_b3ca_6ee4_6427, 0xf22a_76fc_b967_ee59].into_iter().collect();
    let mut ids: BTreeSet<u64> = tables.into_iter().flat_map(|(_, xs)| xs).collect();
    ids.extend(&sites);
    ids.insert(0xdeadbeefcafe0011);
    static HEAD: std::sync::OnceLock<[u8; 32]> = std::sync::OnceLock::new();
    let changed = scoped_digest(&HEAD, include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/src/emit/rayquery-candidate.txt")));
    let base = scoped_rayquery_digest();
    assert_ne!(base, changed);
    let program = cs_program(false, [64, 1, 1]);
    let mut hits = 0;
    for &h in &ids {
        let digest = |src| rules_digest_with_scoped(
            h, Some(&program), Rules::default(), true, src, scoped_sites_plan_digest(),
            scoped_alike_digest(), scoped_own_bits_digest(), scoped_pairs_digest(),
            scoped_intersect_digest(), scoped_perm_digest(), scoped_counted_digest(), None
        );
        let different = digest(base) != digest(changed);
        assert_eq!(different, sites.contains(&h), "program {h:016x}");
        hits += usize::from(different);
    }
    println!("Actual patch source digest change: {hits}/{} identifiers; unchanged non-site controls: {}", ids.len(), ids.len() - hits);
}
