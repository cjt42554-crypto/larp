    /// [`Self::f16_bits`] toward zero with a checked host conversion.
    fn f16_bits_rtz_native(&mut self, f: V) -> V {
        let c = self.cur;
        let i32t = self.s.t.i32;
        let f32t = self.s.t.f32;
        let r = self.s.op(c, "legacyF32ToF16", Attr::ReadNone, i32t, 130, &[f]);
        let x = self.as_int(f);
        let k = |l: &mut Self, v: u32| l.s.m.i32(v);
        let (k13, k16) = (k(self, 13), k(self, 16));
        let sign_mask = k(self, 0x8000);
        let sign = self.s.m.bin(c, Bin::LShr, x, k16);
        let sign = self.s.m.bin(c, Bin::And, sign, sign_mask);
        let abs_mask = k(self, 0x7fff_ffff);
        let a = self.s.m.bin(c, Bin::And, x, abs_mask);

        // Widen the unsigned half magnitude. For normal finite in-range inputs the
        // host returns one of the two adjacent encodings. Only the upper one overshoots.
        let half_mask = k(self, 0x7fff);
        let native = self.s.m.bin(c, Bin::And, r, half_mask);
        let widened = self.s.op(c, "legacyF16ToF32", Attr::ReadNone, f32t, 131, &[native]);
        let widened = self.as_int(widened);
        let over = self.s.m.cmp(c, pred::IUGT, widened, a);
        let decrement = self.s.m.cast(c, Cast::ZExt, over, i32t);
        let normal = self.s.m.bin(c, Bin::Sub, native, decrement);

        // Compute subnormal halves in units of 2^-24. This keeps the result even if the
        // host flushes the narrowed or widened half. An f32 denormal shifts entirely out.
        let k23 = k(self, 23);
        let e = self.s.m.bin(c, Bin::LShr, a, k23);
        let k126 = k(self, 126);
        let shift = self.s.m.bin(c, Bin::Sub, k126, e);
        let k31 = k(self, 31);
        let shift = self.s.op(c, "binary.i32", Attr::ReadNone, i32t, 40, &[shift, k31]); // UMin
        let frac = k(self, 0x7f_ffff);
        let hidden = k(self, 0x80_0000);
        let mantissa = self.s.m.bin(c, Bin::And, a, frac);
        let mantissa = self.s.m.bin(c, Bin::Or, mantissa, hidden);
        let den = self.s.m.bin(c, Bin::LShr, mantissa, shift);
        let min_normal = k(self, 0x3880_0000);
        let small = self.s.m.cmp(c, pred::IULT, a, min_normal);
        let numeric = self.s.m.select(c, small, den, normal);

        // Restore signed zero, infinities and finite saturation from the original input.
        let max_finite = k(self, 0x477f_e000);
        let max_half = k(self, 0x7bff);
        let above = self.s.m.cmp(c, pred::IUGT, a, max_finite);
        let numeric = self.s.m.select(c, above, max_half, numeric);
        let infinity = k(self, 0x7f80_0000);
        let half_inf = k(self, 0x7c00);
        let is_inf = self.s.m.cmp(c, pred::EQ, a, infinity);
        let numeric = self.s.m.select(c, is_inf, half_inf, numeric);

        // Preserve the input's sign and the top of its payload, with the quiet bit set.
        let is_nan = self.s.m.cmp(c, pred::IUGT, a, infinity);
        let payload = self.s.m.bin(c, Bin::LShr, a, k13);
        let (low10, quiet) = (k(self, 0x3ff), k(self, 0x7e00));
        let payload = self.s.m.bin(c, Bin::And, payload, low10);
        let nan = self.s.m.bin(c, Bin::Or, payload, quiet);
        let result = self.s.m.select(c, is_nan, nan, numeric);
        self.s.m.bin(c, Bin::Or, result, sign)
    }
