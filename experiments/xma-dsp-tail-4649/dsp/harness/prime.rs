
// Standalone harness seam for placing a known periodic stream in the ring.
impl ConvolutionState {
    pub(super) fn seed_periodic_history<const PERIOD: usize>(
        &mut self,
        input: &[[f32; BLOCK_SIZE]; PERIOD],
    ) {
        let plan = fft_plan();
        let mut buf = Spectrum::ZERO;
        let spectra: [Spectrum; PERIOD] = std::array::from_fn(|phase| {
            pack_zero_padded_input(&input[phase], &mut buf, plan);
            fft1024::<false, true>(&mut buf, plan);
            let mut spectrum = Spectrum::ZERO;
            r2c_unpack(&buf, &mut spectrum, plan);
            spectrum
        });
        let n = self.num_partitions;
        self.ring_head = n - 1;
        for delay in 0..n {
            let phase = (PERIOD - delay % PERIOD) % PERIOD;
            self.ring[ring_slot(self.ring_head, n, delay)].clone_from(&spectra[phase]);
        }
    }
}
