    /// Round in narrow fixed point when a normalized coordinate lands on a threshold.
    /// Outside the positive unit interval use the full signed fixed-point path.
    fn rounded_point_coordinate(&mut self, coord: V, dimension: V) -> V {
        let c = self.cur;
        let i32t = self.s.t.i32;
        let f32t = self.s.t.f32;
        let bits = self.as_int(coord);
        let unit = self.s.m.i32(1f32.to_bits());
        let coord_in_range = self.s.m.cmp(c, pred::IULE, bits, unit);
        let one = self.s.m.i32(1);
        let max_index = self.s.m.i32(16383);
        let last = self.s.m.bin(c, Bin::Sub, dimension, one);
        let size_in_range = self.s.m.cmp(c, pred::IULE, last, max_index);
        let in_range = self.s.m.bin(c, Bin::And, coord_in_range, size_in_range);
        let normalized = self.s.m.new_block();
        let signed = self.s.m.new_block();
        let join = self.s.m.new_block();
        self.s.m.terminate(c, Term::CondBr(in_range, normalized, signed));

        self.cur = signed;
        let fallback = self.rounded_point_coordinate_integer(coord, dimension);
        self.s.m.terminate(signed, Term::Br(join));

        self.cur = normalized;
        let size = self.s.m.cast(normalized, Cast::UiToFp, dimension, f32t);
        let step = self.s.m.f32((1.0f32 / 512.0).to_bits());
        let q = self.s.m.bin(normalized, Bin::Mul, coord, size);
        let shifted = self.s.m.bin(normalized, Bin::Add, q, step);
        let cell = self.unary(27, shifted); // Round_ni (floor)
        let cutoff = self.s.m.bin(normalized, Bin::Sub, cell, step);
        let at_cutoff = self.s.m.cmp(normalized, pred::OEQ, q, cutoff);
        let residual = self.s.m.new_block();
        let choose = self.s.m.new_block();
        self.s.m.terminate(normalized, Term::CondBr(at_cutoff, residual, choose));

        // At a represented cutoff, the input's biased exponent is between 112 and 127.
        // The signed residual is at most 8192 in magnitude, so its low dword gives its sign.
        let k23 = self.s.m.i32(23);
        let exponent = self.s.m.bin(residual, Bin::LShr, bits, k23);
        let k141 = self.s.m.i32(141);
        let shift = self.s.m.bin(residual, Bin::Sub, k141, exponent);
        let cell_i = self.s.m.cast(residual, Cast::FpToUi, cell, i32t);
        let k9 = self.s.m.i32(9);
        let threshold = self.s.m.bin(residual, Bin::Shl, cell_i, k9);
        let threshold = self.s.m.bin(residual, Bin::Sub, threshold, one);
        let threshold = self.s.m.bin(residual, Bin::Shl, threshold, shift);
        let mant_mask = self.s.m.i32(0x7f_ffff);
        let hidden_bit = self.s.m.i32(0x80_0000);
        let mantissa = self.s.m.bin(residual, Bin::And, bits, mant_mask);
        let mantissa = self.s.m.bin(residual, Bin::Or, mantissa, hidden_bit);
        let product = self.s.m.bin(residual, Bin::Mul, mantissa, dimension);
        let difference = self.s.m.bin(residual, Bin::Sub, product, threshold);
        let zero = self.s.m.i32(0);
        let before = self.s.m.cmp(residual, pred::SLT, difference, zero);
        let previous = self.s.m.f32((-1.0f32).to_bits());
        let zero = self.s.m.f32(0);
        let correction = self.s.m.select(residual, before, previous, zero);
        let adjusted = self.s.m.bin(residual, Bin::Add, cell, correction);
        self.s.m.terminate(residual, Term::Br(choose));

        let rounded = self.s.m.phi(choose, f32t);
        self.s.m.set_phi(rounded, vec![(cell, normalized), (adjusted, residual)]);
        let half = self.s.m.f32(0.5f32.to_bits());
        let center = self.s.m.bin(choose, Bin::Add, rounded, half);
        let center = self.s.m.bin(choose, Bin::SDiv, center, size);
        self.s.m.terminate(choose, Term::Br(join));

        self.cur = join;
        let coordinate = self.s.m.phi(join, f32t);
        self.s.m.set_phi(coordinate, vec![(fallback, signed), (center, choose)]);
        coordinate
    }
