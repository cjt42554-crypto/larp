# Read an FP16 wave capture

Run `python3 -B report.py /path/to/play.log` from this directory on the computer where the diagnostic capture ran. The script prints JSON containing the recording identifiers, counts and rates for each complete dispatch window. The log stays local. It supports the default text log, UTF-8 and PowerShell UTF-16 output, with or without ANSI color escapes.

`percent_waves_with_hits` counts a wave once when any of its active lanes meets the boundary predicate. `percent_active_lanes_with_hits` weights by the number of active lanes. For example, if one lane in every full wave of 32 hits, the first rate is 100% and the second is 3.125%. Per-site rows identify the guest byte offset, FMA operation, packed half and actual host wave width. Distinct recordings are reported independently.

An explicit zero-visit window has zero counts and `null` rates. A `missing` event retains its status and reason. An `incomplete` window has malformed rows, missing metadata, duplicate buckets or totals that disagree with the report header. Neither contributes to a rate. `production_programs_without_an_event` lists the selected program hashes absent from this file. That field reports only what the log contains.

The source records predicate decisions in a selected dispatch. Interleaved frame timings must be collected with FP16 wave capture disabled in both runs. [Original measurement request](https://github.com/larpcity/larp/issues/4184#issuecomment-7552372329)

The script was also run on the real output from three synthetic runtime configurations on each physical adapter. It recovered 4,097 hits in 4,097 wave visits, zero hits in a separate 12,289-visit window, and kept the two fence-delayed recordings distinct. The counter-wrap control yielded a `missing` window on each GPU. These are validation data from authored shaders.

```sh
python3 -B -m unittest test_report.py
python3 -B report.py /path/to/play.log > wave-summary.json
```

From the package root use `python3 -B report/report.py /path/to/play.log`. The root [capture instructions](../README.md) explain how to enable the probe and set up a separate timing run.
