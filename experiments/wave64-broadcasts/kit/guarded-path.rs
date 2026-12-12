    let force = std::env::var_os("PROBE_SEED").is_some();
    let exchange = std::env::var_os("PROBE_EXCHANGE").is_some();
    let lower_it = || {
        if force {
            super::widen_with(&c, 0, native, &p, false, vec![0], None)
        } else {
            super::widen(&c, 0, native, &p, false, Some((&st, &io, &res)))
        }
    };
    let result = if exchange { lower_it() } else { lower::with_made(lower_it) }?;
    let widened = super::WIDENED.get();
    let wide = structure::structure_wide(&p, &[0].into_iter().collect())?;
    let all = lower::all_lane_blocks(&wide).expect("full wave arm");
    let proof = super::made::find(&p, &wide, &all);
    eprintln!("branch_widened={widened} width={:?} eligible={} operands={} exchange={exchange}",result.1,proof.reads.len(),proof.needed.len());
    assert_eq!(widened, 1);
    assert_eq!(result.1, Some(32));
    assert_eq!(proof.reads.len(), 1);
    Ok(result.0)
