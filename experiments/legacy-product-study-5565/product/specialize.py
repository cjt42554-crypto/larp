"""Integer-input shortcuts, retaining the generic floating fallback."""

SPECIAL=("umin","hybrid","mixbits")
LOWEST='self.s.op(c, "binary.i32", Attr::ReadNone, self.s.t.i32, 40, &[lhs, rhs])'
PAIR="""            // A converted zero is positive. When exactly one cast is unsigned,
            // only zero from that cast can multiply a negative factor.
            let check = match (lcast, rcast) {
                (Cast::UiToFp, Cast::UiToFp) => return m,
                (Cast::UiToFp, _) => lhs,
                (_, Cast::UiToFp) => rhs,
                _ => @LAST@,
            };"""
POST="""{
                    let bits = self.as_int(m);
                    let neg_zero = self.s.m.i32(0x8000_0000);
                    let needs_zero = self.s.m.cmp(c, pred::EQ, bits, neg_zero);
                    let value = self.s.m.select(c, needs_zero, izero, bits);
                    return self.as_float(value);
                }"""


def specialize(target,original,variant,replace):
    assert variant in SPECIAL
    inputs="Some(lhs), Some(rhs)"
    body="            let check = "+LOWEST+";"
    if variant!="umin":
        file=target/"bitcode.rs"
        s=replace(file.read_text(),"int32_to_f32_source(&self, v: V) -> Option<V>",
                  "int32_to_f32_source(&self, v: V) -> Option<(V, Cast)>")
        i=s.index("fn int32_to_f32_source")
        j=s.index("\n    }",i)
        f=replace(s[i:j],"Cast::SiToFp | Cast::UiToFp, input", "cast @ (Cast::SiToFp | Cast::UiToFp), input")
        file.write_text(s[:i]+replace(f,".then_some(input)",".then_some((input, cast))")+s[j:])
        inputs="Some((lhs, lcast)), Some((rhs, rcast))"
        body=replace(PAIR,"@LAST@",POST if variant=="mixbits" else LOWEST)
    code="""        if let (@INPUT@) = (
            self.s.m.int32_to_f32_source(a),
            self.s.m.int32_to_f32_source(b),
        ) {
            let izero = self.s.m.i32(0);
@BODY@
            let needs_zero = self.s.m.cmp(c, pred::EQ, check, izero);
            return self.s.m.select(c, needs_zero, zero, m);
        }
""".replace("@INPUT@",inputs).replace("@BODY@",body)
    start=original.index('    fn legacy_mul(')
    end=original.index('    // ---- lane booleans',start)
    marker="        let az = self.s.m.cmp(c, pred::OEQ, a, zero);"
    (target/"lower.rs").write_text(original[:start]+replace(original[start:end],marker,code+marker)+original[end:])
