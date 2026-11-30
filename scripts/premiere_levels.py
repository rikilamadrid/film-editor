#!/usr/bin/env python3
"""Premiere's internal audio scales, converted to and from dB. Standard library only.

Verified on Premiere 26.3 (production measurements):

- Clip Volume 'Level' (read or set through effect properties) is linear gain x 10^(-15/20), so 0 dB reads
  0.17783 and the value carries 15 dB of headroom: dB = 20*log10(value) + 15.
- Hard Limiter 'Maximum Amplitude' is normalised and linear in dB: 1.0 = 0 dB, 0.0 = -100 dB, so
  dB = (value - 1) * 100. 0.975 = -2.5 dB; 0.85 = -15 dB (a production mistake that crushed LRA 5.7 -> 2.0).
- Hard Limiter 'Maximum Amplitude' is property index 1 and 'Limit True Peak' index 7; set the latter to 1.

  premiere_levels.py level 3.0          dB -> clip Level value (and back with --reverse)
  premiere_levels.py limiter -2.5       dB -> Maximum Amplitude value (and back with --reverse)
"""
import argparse
import math

LEVEL_HEADROOM_DB = 15.0
LEVEL_UNITY = 10 ** (-LEVEL_HEADROOM_DB / 20)          # 0.177827..., the Level value of 0 dB
LIMITER_FLOOR_DB = -100.0
LIMIT_TRUE_PEAK_INDEX = 7
MAX_AMPLITUDE_INDEX = 1                               # Hard Limiter 'Maximum Amplitude' (26.3)


def db_to_level(db):
    """Clip Volume Level value for a gain in dB."""
    return 10 ** ((db - LEVEL_HEADROOM_DB) / 20)


def level_to_db(value):
    if value <= 0:
        return float("-inf")
    return 20 * math.log10(value) + LEVEL_HEADROOM_DB


def db_to_limiter(db):
    """Hard Limiter Maximum Amplitude for a ceiling in dBFS (0 to -100)."""
    if not LIMITER_FLOOR_DB <= db <= 0:
        raise ValueError(f"limiter ceiling {db} dB is outside 0 .. {LIMITER_FLOOR_DB:g} dB")
    return 1 + db / -LIMITER_FLOOR_DB


def limiter_to_db(value):
    if not 0 <= value <= 1:
        raise ValueError(f"Maximum Amplitude {value} is outside 0 .. 1")
    return (value - 1) * -LIMITER_FLOOR_DB


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scale", choices=["level", "limiter"])
    ap.add_argument("value", type=float)
    ap.add_argument("--reverse", action="store_true", help="convert a Premiere value to dB")
    a = ap.parse_args(argv)
    if a.scale == "level":
        print(f"{level_to_db(a.value):.3f} dB" if a.reverse else f"{db_to_level(a.value):.5f}")
    else:
        print(f"{limiter_to_db(a.value):.3f} dB" if a.reverse else f"{db_to_limiter(a.value):.5f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
