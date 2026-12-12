#!/usr/bin/env bash
# Exercise real decoding and worker tests, avoiding bodies gated on AVX2.
set -euo pipefail
out=$(realpath -e "$1")
cd "$out"
qemu=${QEMU_X86_64:-qemu-x86_64}
cat >cpu.rs <<'RS'
fn main() {
    assert!(!std::is_x86_feature_detected!("avx2"));
    println!("AVX2 unavailable");
}
RS
rustc --edition 2024 cpu.rs -o cpu
run=(timeout --kill-after=5 120 "$qemu" -cpu max,avx2=off)
"${run[@]}" ./cpu |grep -Fx 'AVX2 unavailable'
if [[ ${2:-candidate} == clean ]];then
    formats=(simd both)
    audio=(worker both)
else
    formats=(stack)
    audio=(worker progress test stack)
fi
for arm in "${formats[@]}";do
    file="scalar-$arm-formats"
    "${run[@]}" "./native-$arm-larp-formats.bin" --exact --test-threads=1 \
        xma::tests::synthetic_benchmark_frames_end_with_two_trailer_bits \
        xma::tests::a_stereo_frame_decodes_to_its_pinned_samples \
        xma::tests::a_loud_stream_goes_on_in_another_decoder_unchanged \
        xma::tests::stereo_fixture_declares_the_coded_payload_and_two_trailer_bits >"$file.log" 2>&1
    grep -Fq 'test result: ok. 4 passed; 0 failed;' "$file.log"
    printf '%s\tformats\t4\n' "$arm" |tee -a scalar.tsv
done
for arm in "${audio[@]}";do
    file="scalar-$arm-audio"
    filters=(audio::tests::serial_and_two_worker_partitions_produce_identical_output)
    if [[ "$arm" == test || "$arm" == stack ]];then filters+=(audio::xma_worker_tests::advance_read_dispatches_only_valid_slot_wakes);fi
    "${run[@]}" "./native-$arm-larp-audio-tests.bin" --exact --test-threads=1 "${filters[@]}" >"$file.log" 2>&1
    grep -Fq "test result: ok. ${#filters[@]} passed; 0 failed;" "$file.log"
    printf '%s\taudio\t%s\n' "$arm" "${#filters[@]}" |tee -a scalar.tsv
done
