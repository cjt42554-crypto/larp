
// The companion alias.s supplies these GFX1036 body words. Both guest wave
// widths encode the cndmask with scalar base 2 and different operand widths.
const ALIAS_BODY: &[u32] = &[
    0xbf8c_c07f,
    0x810c_0202,
    0xbe8e_0400,
    0x8f8e_0f0e,
    0x4a0a_0402,
    0x7e7c_0301,
    0x7e7e_0305,
    0xd543_003e, 0x04fe_7d3f,
    0xd543_0004, 0x04f9_ff3e, 0x0000_0123,
    0x7e0c_020e,
    0x7e0e_020f,
    0xd6ff_0006, 0x0002_0d07,
    0x4a00_7d04,
    0x4a00_0d00,
    0x4a00_0f00,
    0x4a00_000c,
    0x7e0c_0280,
    0xd938_0100, 0x0004_0406,
    0xbf8c_c07f,
    0xd9dc_0100, 0x0800_0006,
    0xbf8c_c07f,
    0x4a00_1100,
    0x4a00_1300,
    0x4a00_1500,
    0x4a00_1700,
    0x7d8a_7d05,
    0xd501_0000, 0x01aa_0105,
];

fn alias_fixture_inst(program: &ir::Program, first_word: u32) -> &ir::Inst {
    let mut matching = program
        .blocks
        .iter()
        .flat_map(|block| &block.insts)
        .filter(|inst| inst.machine.words[0] == first_word);
    let inst = matching.next().expect("fixture instruction is present in IR");
    assert!(matching.next().is_none(), "ambiguous instruction {first_word:#010x}");
    inst
}

fn assert_alias_effects(program: &ir::Program) {
    use larp_shader::gfx10::{Fields, Operand};
    use larp_shader::ir::{EXEC, Reg, Reg::{S, Scc, V}};

    let sgpr = |code, dwords| Operand::Scalar { code, dwords };
    let vgpr = |reg, dwords| Operand::Vector { reg, dwords };
    let exec = if program.wave64 { &[S(EXEC), S(EXEC + 1)][..] } else { &[S(EXEC)][..] };
    let mask_regs = if program.wave64 { &[V(5), V(0), S(106), S(107)][..] } else { &[V(5), V(0), S(106)][..] };
    let mask_width = if program.wave64 { 2 } else { 1 };

    struct Case<'a> {
        first: u32,
        words: usize,
        operands: &'a [Operand],
        explicit: &'a [Reg],
        old_destination: &'a [Reg],
        writes: &'a [Reg],
    }

    let cases = [
        Case { first: 0x810c_0202, words: 1,
            operands: &[sgpr(2, 1), sgpr(2, 1)], explicit: &[S(2)],
            old_destination: &[], writes: &[S(12), Scc] },
        Case { first: 0x8f8e_0f0e, words: 1,
            operands: &[sgpr(14, 2), sgpr(15, 1)], explicit: &[S(14), S(15)],
            old_destination: &[], writes: &[S(14), S(15), Scc] },
        Case { first: 0x4a0a_0402, words: 1,
            operands: &[sgpr(2, 1), vgpr(2, 1)], explicit: &[S(2), V(2)],
            old_destination: &[V(5)], writes: &[V(5)] },
        Case { first: 0xd543_003e, words: 2,
            operands: &[vgpr(63, 1), vgpr(62, 1), vgpr(63, 1)], explicit: &[V(63), V(62)],
            old_destination: &[], writes: &[V(62)] },
        Case { first: 0xd543_0004, words: 3,
            operands: &[vgpr(62, 1), Operand::Literal(0x123), vgpr(62, 1)], explicit: &[V(62)],
            old_destination: &[V(4)], writes: &[V(4)] },
        Case { first: 0xd6ff_0006, words: 2,
            operands: &[vgpr(7, 1), vgpr(6, 2)], explicit: &[V(7), V(6)],
            old_destination: &[], writes: &[V(6), V(7)] },
        Case { first: 0xd938_0100, words: 2,
            operands: &[vgpr(4, 2), vgpr(4, 2)], explicit: &[V(6), V(4), V(5)],
            old_destination: &[], writes: &[] },
        Case { first: 0xd9dc_0100, words: 2,
            operands: &[], explicit: &[V(6)],
            old_destination: &[V(8), V(9), V(10), V(11)], writes: &[V(8), V(9), V(10), V(11)] },
        Case { first: 0xd501_0000, words: 2,
            operands: &[vgpr(5, 1), vgpr(0, 1), sgpr(106, mask_width)], explicit: mask_regs,
            old_destination: &[], writes: &[V(0)] },
    ];

    for case in cases {
        let inst = alias_fixture_inst(program, case.first);
        let start = ALIAS_BODY.iter().position(|word| *word == case.first).expect("encoded fixture word");
        assert_eq!(&inst.machine.words[..], &ALIAS_BODY[start..start + case.words], "{} length or words", inst.name());
        let (sources, active_mask): (&[Operand], &[Reg]) = match &inst.fields {
            Fields::Sop { src, .. } => (&src[..], &[]),
            Fields::Valu(v) => (&v.src[..], exec),
            Fields::Ds { data, .. } => (&data[..], exec),
            _ => panic!("unexpected fields for {}", inst.name()),
        };
        assert_eq!(sources, case.operands, "{} operand positions", inst.name());
        let reads = inst.reads.iter().map(|&(reg, _)| reg).collect::<Vec<_>>();
        let expected: Vec<_> = case.explicit.iter().chain(active_mask).chain(case.old_destination).copied().collect();
        assert_eq!(reads, expected, "{} first-seen reads", inst.name());
        let writes = inst.writes.iter().map(|&(reg, _)| reg).collect::<Vec<_>>();
        assert_eq!(writes, case.writes, "{} writes", inst.name());
    }

    let scalar_move = alias_fixture_inst(program, 0xbe8e_0400);
    let scalar_shift = alias_fixture_inst(program, 0x8f8e_0f0e);
    for reg in [S(14), S(15)] {
        assert_eq!(scalar_shift.read(reg), scalar_move.write(reg), "old scalar pair {reg:?}");
        assert_ne!(scalar_shift.read(reg), scalar_shift.write(reg), "new scalar pair {reg:?}");
    }
    let vector_shift = alias_fixture_inst(program, 0xd6ff_0006);
    for (reg, first) in [(V(6), 0x7e0c_020e), (V(7), 0x7e0e_020f)] {
        assert_eq!(vector_shift.read(reg), alias_fixture_inst(program, first).write(reg), "old vector pair {reg:?}");
        assert_ne!(vector_shift.read(reg), vector_shift.write(reg), "new vector pair {reg:?}");
    }
}

#[test]
#[ignore = "run alone for process-wide host wave selection"]
fn repeated_register_operand_parity() -> Result<(), Box<dyn std::error::Error>> {
    let output = std::env::var_os("PARITY_DXIL_DIR").map(std::path::PathBuf::from);
    for (guest_wave64, host_wave) in [(false, 32), (true, 64)] {
        emit::set_host_max_wave(host_wave);
        let mut native = build_compute(ALIAS_BODY, [1, 1, 1], guest_wave64);
        native.vgprs = 64;
        let StageIo::Cs(cs) = &mut native.io else { unreachable!("compute fixture") };
        cs.rsrc2 |= 1 << 15; // One 512-byte LDS granule for the two 8-byte locations.
        let program = ir::build(&native.code, native.wave64, native.vgprs)?;
        assert_alias_effects(&program);
        let shader = translate_fixture(&native, &[]);
        assert!(shader.dxil.starts_with(b"DXBC"));
        let hash = blake3::hash(&shader.dxil);
        println!("\nALIAS_PARITY wave{host_wave} len={} blake3={}", shader.dxil.len(), hash.to_hex());
        if let Some(ref directory) = output {
            std::fs::write(directory.join(format!("alias-wave{host_wave}.dxil")), &shader.dxil)?;
        }
    }
    Ok(())
}
