set pagination off
set confirm off
set debuginfod enabled off
set debug auto-load off
set disable-randomization off
set print thread-events off
break 'larp_formats::xma::window_overlap_avx2'
commands 1
    silent
    printf "AVX2_HIT window_overlap_avx2\n"
    disable 1
    continue
end
break 'larp_formats::xma::push_pcm_mono_avx2'
commands 2
    silent
    printf "AVX2_HIT push_pcm_mono_avx2\n"
    disable 2
    continue
end
break 'larp_formats::xma::push_pcm_stereo_avx2'
commands 3
    silent
    printf "AVX2_HIT push_pcm_stereo_avx2\n"
    disable 3
    continue
end
run
