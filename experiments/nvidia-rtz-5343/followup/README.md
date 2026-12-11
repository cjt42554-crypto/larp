# Measuring two ways to preserve guest RTZ

The original NVIDIA opt-in emitted `legacyF32ToF16` for guest toward-zero conversions. On RTX 5060 Laptop through vkd3d-proton the instruction packed to nearest even. The earlier experiment records the actual vendor check, environment switch and per-input output. [Original reproduction](../README.md)

| Implementation | Packed / scalar instructions in the single-operation fixture | Large RTX dispatch, paired median vs integer | Large Radeon dispatch, paired median vs integer |
| --- | ---: | ---: | ---: |
| Default integer conversion | 86 / 62 | Reference | Reference |
| PR native opt-in on RTX | 56 / 47 | Correctness differs on this backend | Vendor gate keeps the default |
| Native conversion with an overshoot check and subnormal handling | 92 / 65 | +42.60% | Vendor gate keeps the default |
| Direct scaling for subnormal RTZ, using the regular integer code for normal halves | 76 / 57 | −14.63% | −16.87% |

The checked native version matched all 268 inputs on both affected GPU operations with the real NVIDIA opt-in enabled. Its integer repair also covers half-subnormal flushing and finite overflow. Stock nearest-even results were preserved. [Checked native patch, oracles and readbacks](checked-native/README.md)

The scaled version leaves the experimental native switch unset. It changes the subnormal calculation in the ordinary RTZ lowering and needs no adapter or backend test. The CPU implementation matched an independent interval oracle for all 4,294,967,296 binary32 bit patterns with flush/denormals-as-zero disabled, then again with them enabled. Each GPU checked 268 inputs on each of the two RTZ paths and the nearest-even control. [Ordinary lowering, tested main commit and numerical evidence](scaled/README.md)

The large GPU workload launches 262,144 threads, each performing 16 guest packed conversions on finite normal floats. Each comparison has its own paired integer baseline. Corrected native increased the RTX median from 21.056 to 29.664 µs. Scaled RTZ reduced it from 19.552 to 16.736 µs on RTX and 816.840 to 676.100 µs on Radeon. On the smaller 16,384-thread RTX workload the scaled result's interquartile range crosses zero. These data measure the synthetic dispatch. Title-frame impact and native Windows timing remain unmeasured. [Fixtures, complete output verification and raw GPU ticks](timing/README.md)
