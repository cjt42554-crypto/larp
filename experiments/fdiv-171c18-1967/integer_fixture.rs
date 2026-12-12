use super::*;
use crate::emit::{fdiv_readback_cases::{FIXTURES, MARKER_XOR, Numerator}, shader::Shader};

#[test]
#[ignore = "builds synthetic SDiv DXIL containers for the hardware readback test"]
fn write_fdiv_fixtures() {
    let dir = std::path::PathBuf::from(
        std::env::var_os("LARP_FDIV_FIXTURE_OUTPUT").expect("fixture output directory"),
    );
    let candidate = std::env::var("LARP_FDIV_FIXTURE_VARIANT").as_deref() == Ok("candidate");
    for fixture in FIXTURES {
        let mut s = Shader::new(false);
        s.threads = Some([1, 1, 1]);
        let b = s.entry;
        let ft = s.t.f32;
        let it = s.t.i32;
        let zero = s.m.i32(0);
        let four = s.m.i32(4);
        let undef = s.m.undef(it);
        let source = s.root_srv_handle(0);
        let out = s.root_uav_handle(1);
        let mask = s.m.i8(7);
        let res = s.m.named_struct("dx.types.ResRet.i32", vec![it; 5]);
        let data = s.op(b, "rawBufferLoad.i32", Attr::ReadOnly, res, 139, &[source, zero, undef, mask, four]);
        let x = s.m.extract(b, data, 0);
        let y = s.m.extract(b, data, 1);
        let marker = s.m.extract(b, data, 2);
        let xor = s.m.i32(MARKER_XOR);
        let marker = s.m.bin(b, Bin::Xor, marker, xor);
        let a = match fixture.numerator {
            Numerator::Unsigned => s.m.cast(b, Cast::UiToFp, x, ft),
            Numerator::RawBits => s.m.cast(b, Cast::Bitcast, x, ft),
            Numerator::Literal(bits) => s.m.f32(bits),
        };
        let rhs = s.m.cast(b, Cast::UiToFp, y, ft);
        let k = s.m.f32(fixture.divisor);
        let q = s.m.bin(b, Bin::SDiv, a, k);
        let product = s.m.bin(b, Bin::Mul, q, rhs);
        let f0 = s.m.f32(0);
        // Treat only the negative control here. A converted u32 divided by
        // -255 is either zero or normal, so the source tests are exact.
        let (qz, rz) = if candidate && fixture.name == "negative" {
            assert_eq!(fixture.divisor, (-255.0f32).to_bits());
            assert!(matches!(fixture.numerator, Numerator::Unsigned));
            (s.m.cmp(b, pred::EQ, x, zero), s.m.cmp(b, pred::EQ, y, zero))
        } else {
            (s.m.cmp(b, pred::OEQ, q, f0), s.m.cmp(b, pred::OEQ, rhs, f0))
        };
        let either = s.m.bin(b, Bin::Or, qz, rz);
        let legacy = s.m.select(b, either, f0, product);
        let q_word = s.m.cast(b, Cast::Bitcast, q, it);
        let legacy_word = s.m.cast(b, Cast::Bitcast, legacy, it);
        let plain_word = s.m.cast(b, Cast::Bitcast, product, it);
        let mask = s.m.i8(15);
        s.op(b, "rawBufferStore.i32", Attr::NoUnwind, s.t.void, 140,
            &[out, zero, undef, q_word, legacy_word, plain_word, marker, mask, four]);
        s.m.terminate(b, Term::Ret);
        s.m.optimise(FOLD | DEAD);
        let count = s.m.blocks.iter().flat_map(|block| &block.body).filter(|&&id| {
            matches!(s.m.insts[id as usize].op, Op::Select(..))
        }).count();
        let expected = usize::from(!fixture.folds);
        eprintln!("fixture={} selects={count} expected={expected}", fixture.name);
        assert_eq!(count, expected, "{} guard", fixture.name);
        std::fs::write(dir.join(format!("{}.dxil", fixture.name)), s.finish()).expect("write fixture DXIL");
    }
}
