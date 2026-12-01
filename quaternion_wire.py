"""Bounded signed-15-bit rotation decoding independent of research decoder versions."""
import math


def read_rotation(reader):
    first, packed = reader.u16be(), reader.u32be()
    mode = packed >> 30
    def component(value):
        value &= 0x7fff
        if value & 0x4000:
            value -= 0x8000
        return value / (16383.0 * math.sqrt(2.0))
    values = [component(first), component(packed >> 15), component(packed)]
    q = [0.0] * 4
    for index, value in zip((i for i in range(4) if i != mode), values):
        q[index] = value
    q[mode] = math.sqrt(max(0.0, 1.0 - sum(value * value for value in values)))
    x, y, z, w = q
    return [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w),
            2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w),
            2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]
