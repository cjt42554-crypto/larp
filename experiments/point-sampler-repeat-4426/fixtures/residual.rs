        // Round to a candidate cell. The only error this can make in
        // the supported range is landing on an integer from just below.
        let q = self.s.m.bin(c, Bin::Mul, coord, size);
        let a = self.s.m.bin(c, Bin::Add, q, step);
        let k = self.unary(27, a);
        let edge = self.s.m.cmp(c, pred::OEQ, a, k);

        // For a normal input u = m / 2^s, s = 150 - exponent >= 20.
        // On the integer edge we need the sign of m*n + 2^(s-9) - k*2^s.
        // This is small enough for the low 20 bits to be a signed
        // remainder. The exponent, implicit bit and k*2^s vanish there.
        let k31 = self.s.m.i32(31);
        let sign = self.s.m.bin(c, Bin::AShr, bits, k31);
        let m = self.s.m.bin(c, Bin::Xor, bits, sign);
        let m = self.s.m.bin(c, Bin::Sub, m, sign);
        let k23 = self.s.m.i32(23);
        let exponent = self.s.m.bin(c, Bin::LShr, abs, k23);
        let k141 = self.s.m.i32(141);
        let k20 = self.s.m.i32(20);
        let shift = self.s.m.bin(c, Bin::Sub, k141, exponent);
        let shift = self.s.op(c, "binary.i32", Attr::ReadNone, i32t, 40, &[shift, k20]);
        let offset = self.s.m.bin(c, Bin::Shl, one, shift);
        let p = self.s.m.bin(c, Bin::Mul, m, dimension);
        let residue = self.s.m.bin(c, Bin::Add, p, offset);
        let k12 = self.s.m.i32(12);
        let high = self.s.m.bin(c, Bin::Shl, residue, k12);
        let zero = self.s.m.i32(0);
        let negative = self.s.m.cmp(c, pred::SLT, high, zero);
        let correct = self.s.m.bin(c, Bin::And, edge, negative);
        let down = self.s.m.f32((-0.5f32).to_bits());
        let up = self.s.m.f32(0.5f32.to_bits());
        let delta = self.s.m.select(c, correct, down, up);
        let center = self.s.m.bin(c, Bin::Add, k, delta);
