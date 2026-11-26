"""Air-purifier sizing: the clean air delivery rate (CADR) a room needs.

Required CADR = room volume x target air changes per hour (ACH). ClearAir targets 4-5 ACH,
in line with the AHAM "2/3 rule" (smoke CADR in cfm >= 2/3 of floor area in ft², which for an
8 ft ceiling is 5 ACH). Source: AHAM, "Room air cleaner certification program" guidance.
"""

from dataclasses import dataclass

M3H_PER_CFM = 0.028316846592 * 60  # 1 ft³/min = 1.699 m³/h (exact from 1 ft = 0.3048 m)
DEFAULT_CEILING_M = 2.7
TARGET_ACH_LOW = 4.0
TARGET_ACH_HIGH = 5.0
AHAM_SOURCE = "AHAM room air cleaner guidance: CADR (cfm) >= 2/3 x room area (ft²), i.e. ~5 ACH"


@dataclass(frozen=True, slots=True)
class PurifierSize:
    volume_m3: float
    cadr_m3h: float
    cadr_cfm: float
    target_ach: float


def purifier_sizing(
    room_m2: float, ceiling_m: float = DEFAULT_CEILING_M, target_ach: float = TARGET_ACH_HIGH
) -> PurifierSize:
    """Minimum CADR for a room. Raises ValueError for non-physical inputs."""
    if room_m2 <= 0 or ceiling_m <= 0 or target_ach <= 0:
        raise ValueError("room size, ceiling height and target ACH must be positive")
    volume = room_m2 * ceiling_m
    cadr = volume * target_ach
    return PurifierSize(
        volume_m3=round(volume, 1),
        cadr_m3h=round(cadr),
        cadr_cfm=round(cadr / M3H_PER_CFM),
        target_ach=target_ach,
    )


def air_changes_per_hour(
    cadr_m3h: float, room_m2: float, ceiling_m: float = DEFAULT_CEILING_M
) -> float:
    """How many times per hour a purifier with this CADR cleans the room's air."""
    if room_m2 <= 0 or ceiling_m <= 0:
        raise ValueError("room size and ceiling height must be positive")
    return round(cadr_m3h / (room_m2 * ceiling_m), 1)


def is_adequate(cadr_m3h: float, room_m2: float, ceiling_m: float = DEFAULT_CEILING_M) -> bool:
    return air_changes_per_hour(cadr_m3h, room_m2, ceiling_m) >= TARGET_ACH_LOW
