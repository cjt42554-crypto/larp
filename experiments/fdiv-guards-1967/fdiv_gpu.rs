use super::*;
use crate::emit::fdiv_readback_cases::{FIXTURES, GuardCheck, MARKER_XOR};

// Generated only after DXV accepts both variants of every fixture.
include!(concat!(env!("LARP_FDIV_VALIDATED_DIR"), "/fixtures.rs"));

fn fixture_shader(dxil: &[u8]) -> HostShader {
    HostShader {
        stage: HwStage::Cs,
        dxil: dxil.to_vec(),
        user_data: Vec::new(),
        samplers: Vec::new(),
        static_samplers: Vec::new(),
        root_cbvs: Vec::new(),
        root_srvs: vec![0],
        root_uavs: vec![1],
        root_indexed_views: Vec::new(),
        half_views: Vec::new(),
        half_accesses: 0,
        lds_meetings: [0; 2],
        constant_reads: Vec::new(),
        slot_views: Vec::new(),
    }
}

#[derive(Clone, Copy, Default)]
struct Counts {
    readbacks: usize,
    marker_errors: usize,
    runs_failed: usize,
    guard_checks: usize,
    guard_errors: usize,
    plain_errors: usize,
}

impl Counts {
    fn failures(&self) -> usize {
        self.marker_errors + self.runs_failed + self.guard_errors + self.plain_errors
    }
}

#[test]
#[ignore = "requires hardware D3D12 and fixtures validated by DXV"]
fn fdiv_legacy_guard_readback_pass2() {
    let _serial = crate::emit::host::GPU_TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let host = device(false).unwrap_or_else(|err| panic!("FDiv readback requires a hardware device: {err}"));
    assert_eq!(SHADERS.len(), FIXTURES.len());
    let tick = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default().subsec_nanos();
    let run_marker = tick ^ std::process::id();
    let variants = ["base", "candidate"];
    let mut counts = [Counts::default(); 2];
    let mut samples = 0u32;
    let mut compared = 0;
    let mut ab_errors = 0;
    let mut nan_payloads = 0;
    let mut nan_encodings = 0;

    for (fixture, &(name, base, candidate)) in FIXTURES.iter().zip(SHADERS) {
        assert_eq!(fixture.name, name);
        let cases: Vec<_> = fixture.cases.iter().map(|&(x, y, _)| {
            samples += 1;
            let expected = (run_marker & 0xffff_0000) | samples;
            [x, y, expected ^ MARKER_XOR, 0]
        }).collect();
        let readbacks: [Option<Vec<u32>>; 2] = std::array::from_fn(|i| {
            match run_and_read(&host, &fixture_shader([base, candidate][i]), &cases, None, 4, true) {
                Ok(words) if words.len() == cases.len() * 4 => Some(words),
                Ok(words) => {
                    counts[i].runs_failed += 1;
                    eprintln!("FDIV_READ_ERROR name={name} variant={} words={} expected={}", variants[i], words.len(), cases.len() * 4);
                    None
                }
                Err(err) => {
                    counts[i].runs_failed += 1;
                    eprintln!("FDIV_READ_ERROR name={name} variant={} error={err}", variants[i]);
                    None
                }
            }
        });
        for (j, (case, &(_, _, control))) in cases.iter().zip(fixture.cases).enumerate() {
            let [x, y, marker, _] = *case;
            let expected_marker = marker ^ MARKER_XOR;
            let words = readbacks.each_ref().map(|got| got.as_ref().map(|got| &got[4*j..4*j+4]));
            let printable = |got: Option<&[u32]>| match got {
                Some(got) => format!("{got:08x?}"),
                None => "missing".to_owned(),
            };
            eprintln!("FDIV_CASE name={name} x={x:08x} y={y:08x} marker={expected_marker:08x} base={} candidate={}",
                printable(words[0]), printable(words[1]));

            let mut valid = [false; 2];
            for (i, got) in words.iter().enumerate() {
                let Some(got) = got else { continue };
                counts[i].readbacks += 1;
                if got[3] != expected_marker {
                    counts[i].marker_errors += 1;
                    eprintln!("FDIV_MARKER_ERROR name={name} variant={} expected={expected_marker:08x} actual={:08x}", variants[i], got[3]);
                    continue;
                }
                valid[i] = true;
                let (plain_ok, plain_expected) = match control {
                    GuardCheck::None => continue,
                    GuardCheck::PlainNaN => (f32::from_bits(got[2]).is_nan(), "NaN"),
                    GuardCheck::PlainNegativeZero => (got[2] == 0x8000_0000, "80000000"),
                };
                counts[i].guard_checks += 1;
                if got[1] != 0 {
                    counts[i].guard_errors += 1;
                    eprintln!("FDIV_GUEST_GUARD_ERROR name={name} variant={} x={x:08x} y={y:08x} expected=00000000 actual={:08x}", variants[i], got[1]);
                }
                if !plain_ok {
                    counts[i].plain_errors += 1;
                    eprintln!("FDIV_PLAIN_CONTROL_ERROR name={name} variant={} x={x:08x} y={y:08x} expected={plain_expected} actual={:08x}", variants[i], got[2]);
                }
            }

            if let [Some(a), Some(b)] = words
                && valid == [true, true]
            {
                compared += 1;
                for (field, (&a, &b)) in ["quotient", "legacy", "plain"].into_iter().zip(a[..3].iter().zip(&b[..3])) {
                    if a == b {
                        continue;
                    }
                    let both_nan = f32::from_bits(a).is_nan() && f32::from_bits(b).is_nan();
                    if both_nan && (a ^ b) & 0x8040_0000 == 0 {
                        nan_payloads += 1;
                        eprintln!("FDIV_NAN_PAYLOAD name={name} x={x:08x} y={y:08x} field={field} base={a:08x} candidate={b:08x}");
                    } else {
                        ab_errors += 1;
                        nan_encodings += usize::from(both_nan);
                        eprintln!("FDIV_AB_ERROR name={name} x={x:08x} y={y:08x} field={field} base={a:08x} candidate={b:08x} nan_encoding={both_nan}");
                    }
                }
            }
        }
    }

    for (variant, count) in variants.into_iter().zip(counts) {
        eprintln!("FDIV_GUEST_SUMMARY variant={variant} readbacks={} guard_checks={} guest_errors={} guard_errors={} plain_errors={} marker_errors={} failed_runs={}",
            count.readbacks, count.guard_checks, count.guard_errors + count.plain_errors,
            count.guard_errors, count.plain_errors, count.marker_errors, count.runs_failed);
    }
    eprintln!("FDIV_AB_SUMMARY fixtures={} expected_cases={samples} compared_cases={compared} differences={ab_errors} nan_payload_differences={nan_payloads} nan_encoding_differences={nan_encodings} run_marker={run_marker:08x}", FIXTURES.len());
    let failures = counts.iter().map(Counts::failures).sum::<usize>() + ab_errors;
    assert!(failures == 0 && compared == samples as usize, "FDiv readback failed with {failures} errors after comparing {compared}/{samples} cases");
    eprintln!("FDIV_READBACK_OK fixtures={} dispatches={} cases={compared}", FIXTURES.len(), samples * 2);
}
