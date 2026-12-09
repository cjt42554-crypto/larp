"""Generate point-sampler witnesses for the untested effective-LOD step in PR #4426."""

from dataclasses import dataclass
from fractions import Fraction as Q
from math import floor
from struct import pack, unpack


BASE_WIDTH = 80
WIDTHS = [BASE_WIDTH >> n for n in range(4)]
HALF_TEXEL_GRID = Q(1, 128)


@dataclass(frozen=True)
class Case:
    name: str
    named: Q
    bias: Q = Q(0)
    minimum: Q = Q(0)
    maximum: Q = Q(3)
    zero_level: bool = False
    overshoot: bool = False


def clamp(number, low, high):
    return min(max(number, low), high)


def f32(number):
    return Q(unpack("<f", pack("<f", float(number)))[0])


def actual_mip(case):
    """Point Mip selection from D3D11.3 Functional Spec §7.18.10 and §7.18.11."""
    lod = clamp(case.named + case.bias, case.minimum, case.maximum)
    return clamp(floor(lod + Q(1, 2)), 0, len(WIDTHS) - 1)


def original_mip(case):
    """PR 332aebd: Round_ne(named LOD) and clamp to the available view levels."""
    return 0 if case.zero_level else clamp(round(case.named), 0, len(WIDTHS) - 1)


def guest_sample(uv, width):
    """RDNA point sample with TRUNC_COORD clear and an n.6 coordinate grid."""
    return floor(Q(round(uv * width * 64), 64))


def host_sample(uv, sampled_width, step_width, grid=None):
    shifted = f32(uv + f32(HALF_TEXEL_GRID / step_width))
    scaled = shifted * sampled_width
    if grid:
        scaled = Q(round(scaled * grid), grid)
    return floor(scaled)


CASES = (
    Case("named_mip_control", Q(2)),
    Case("positive_bias", Q(0), bias=Q(1)),
    Case("point_tie_0_5", Q(1, 2)),
    Case("point_tie_2_5", Q(5, 2)),
    Case("minimum_lod_at_lz", Q(0), minimum=Q(1), zero_level=True),
    Case("negative_lod_plus_bias", Q(-1), bias=Q(2)),
    Case("negative_bias", Q(3, 2), bias=Q(-1), overshoot=True),
    Case("maximum_lod", Q(2), maximum=Q(1), overshoot=True),
)


def main():
    print(
        "case", "actual_mip", "332aebd_step_mip", "texels", "wrong_lod_errors",
        "effective_lod_errors", "example_u_bits", "guest_texel", "wrong_lod_texel",
        sep="\t",
    )
    for case in CASES:
        actual = actual_mip(case)
        original = original_mip(case)
        sampled = WIDTHS[actual]
        pad = Q(3, 256) if case.overshoot else Q(7, 1024)
        comparisons = []
        for k in range(1, sampled):
            uv = f32((Q(k) - pad) / sampled)
            guest = guest_sample(uv, sampled)
            old = host_sample(uv, sampled, WIDTHS[original])
            correct = host_sample(uv, sampled, WIDTHS[actual])
            # The chosen witnesses agree between ideal floor and an example
            # 8-bit rounding before floor. A hardware test will read real texels.
            assert old == host_sample(uv, sampled, WIDTHS[original], 256)
            assert correct == host_sample(uv, sampled, WIDTHS[actual], 256)
            assert correct == guest
            assert guest == k - int(case.overshoot)
            comparisons.append((uv, guest, old, correct))
        wrong_old = sum(guest != old for _, guest, old, _ in comparisons)
        wrong_correct = sum(guest != outcome for _, guest, _, outcome in comparisons)
        assert wrong_old == (len(comparisons) if original != actual else 0)
        uv, guest, old, _ = comparisons[(len(comparisons) - 1) // 2]
        uv_bits = unpack("<I", pack("<f", float(uv)))[0]
        print(
            case.name, actual, original, len(comparisons), wrong_old, wrong_correct,
            f"{uv_bits:08x}", guest, old, sep="\t",
        )


if __name__ == "__main__":
    main()
