    /// Use the center of the n.8 point-sampling cell within D3D's reduced
    /// coordinate range. Keep the original adjustment outside that range.
    fn rounded_point_coordinate(&mut self, coord: V, dimension: V) -> V {
        let c = self.cur;
        let f32t = self.s.t.f32;
        let i32t = self.s.t.i32;
        let step = self.s.m.f32((1.0f32 / 512.0).to_bits());
        let size = self.s.m.cast(c, Cast::UiToFp, dimension, f32t);
        let bias = self.s.m.bin(c, Bin::SDiv, step, size);
        let fallback = self.s.m.bin(c, Bin::Add, coord, bias);

        let bits = self.as_int(coord);
        let abs_mask = self.s.m.i32(0x7FFF_FFFF);
        let limit = self.s.m.i32(10.0f32.to_bits());
        let abs = self.s.m.bin(c, Bin::And, bits, abs_mask);
        let coord_in_range = self.s.m.cmp(c, pred::IULE, abs, limit);
        let one = self.s.m.i32(1);
        let max_index = self.s.m.i32(16383);
        let last = self.s.m.bin(c, Bin::Sub, dimension, one);
        let size_in_range = self.s.m.cmp(c, pred::IULE, last, max_index);
        let in_range = self.s.m.bin(c, Bin::And, coord_in_range, size_in_range);

        let hidden_bit = self.s.m.i32(0x80_0000);
        let mant_mask = self.s.m.i32(0x7F_FFFF);
        let fraction = self.s.m.bin(c, Bin::And, bits, mant_mask);
        let mantissa = self.s.m.bin(c, Bin::Or, fraction, hidden_bit);
        let k31 = self.s.m.i32(31);
        let sign = self.s.m.bin(c, Bin::AShr, bits, k31);
        let mantissa = self.s.m.bin(c, Bin::Xor, mantissa, sign);
        let mantissa = self.s.m.bin(c, Bin::Sub, mantissa, sign);

        // floor(M * n / 2^11) with two products that fit in a signed dword.
        // At |u| <= 10 an f32's remaining shift for 512*u*n is nonnegative.
        let k11 = self.s.m.i32(11);
        let low_mask = self.s.m.i32(0x7FF);
        let upper = self.s.m.bin(c, Bin::AShr, mantissa, k11);
        let lower = self.s.m.bin(c, Bin::And, mantissa, low_mask);
        let upper = self.s.m.bin(c, Bin::Mul, upper, dimension);
        let lower = self.s.m.bin(c, Bin::Mul, lower, dimension);
        let lower = self.s.m.bin(c, Bin::LShr, lower, k11);
        let scaled = self.s.m.bin(c, Bin::Add, upper, lower);
        let k23 = self.s.m.i32(23);
        let exp = self.s.m.bin(c, Bin::LShr, abs, k23);
        let k130 = self.s.m.i32(130);
        let shift = self.s.m.bin(c, Bin::Sub, k130, exp);
        let shift = self.s.op(c, "binary.i32", Attr::ReadNone, i32t, 40, &[shift, k31]);
        let fixed = self.s.m.bin(c, Bin::AShr, scaled, shift);

        // Every cutoff between integer texels is one half-grid step below
        // the integer, with a tie selecting the even fixed-point boundary.
        // A subnormal or zero gives -1 or 0 in "fixed" and selects cell 0.
        let incremented = self.s.m.bin(c, Bin::Add, fixed, one);
        let k9 = self.s.m.i32(9);
        let cell = self.s.m.bin(c, Bin::AShr, incremented, k9);
        let cell = self.s.m.cast(c, Cast::SiToFp, cell, f32t);
        let half = self.s.m.f32(0.5f32.to_bits());
        let center = self.s.m.bin(c, Bin::Add, cell, half);
        let center = self.s.m.bin(c, Bin::SDiv, center, size);
        self.s.m.select(c, in_range, center, fallback)
    }
