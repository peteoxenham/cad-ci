"""Synthetic drawing A. Inches, +Z up, seating plane at z=0. No acceptance logic here."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Size:
    nominal: float
    minus: float = 0
    plus: float = 0

    def __post_init__(self):
        if (not all(type(v) in (float, int) and isfinite(v) for v in (self.nominal, self.minus, self.plus))
                or self.lo <= 0 or min(self.minus, self.plus) < 0):
            raise ValueError("Expected a positive size with nonnegative allowances")

    @property
    def lo(self):
        return self.nominal - self.minus

    @property
    def hi(self):
        return self.nominal + self.plus


def pm(value, tolerance):
    return Size(value, tolerance, tolerance)


@dataclass(frozen=True)
class Screw:
    # Manufacturer callout and nominal dimensions. Bounds are fixture assumptions.
    sku: str = "91251A624"
    thread: str = "3/8-16 UNC RH"
    length: Size = Size(1, .030)
    diameter: Size = Size(.375, .010)
    head: Size = Size(.5625, .0125, .0075)
    height: Size = Size(.375, .007)
    hex_af: float = .3125
    # Bound the blend diameter and usable bearing diameter independently of head OD.
    neck_max: float = .425
    bearing_min: float = .520
    full_from_seat: float | None = .1875
    tip_loss: float | None = .0625


Point = tuple[float, float]


@dataclass(frozen=True)
class Station:
    name: str
    tap: Point
    bore: Point
    counterbore: Point
    screw: Screw | None = Screw()
    washers: int = 0
    thread: str = "3/8-16 UNC RH"
    pilot: Size = pm(.3125, .001)
    point_angle: Size = pm(118, 1)
    drill_to_tip: Size = pm(1.125, .005)
    last_full: Size = pm(.65625, .005)
    entry_loss: float = .0625
    thru: Size = Size(.4375, 0, .002)
    recess: Size = Size(.625, 0, .002)
    seat_depth: Size = pm(.4375, .002)


@dataclass(frozen=True)
class Dowel:
    sku: str = "98381A540"
    diameter: Size = pm(.2502, .0001)
    length: Size = pm(.750, .010)
    press_at: Point = (.750, .375)
    slip_at: Point = (.750, .375)
    press: Size = pm(.24995, .00005)     # Through the plate, open at the back.
    slip: Size = pm(.25225, .00025)      # Blind socket on the block underside.
    socket_depth: Size = pm(.4375, .003)
    insertion: Size = pm(.375, .005)
    radial_position: float = .00025      # Radius per feature, at any depth.
    end_allowance: float = .040          # Exclude chamfer/round on each end.


@dataclass(frozen=True)
class Assembly:
    stations: tuple[Station, ...]
    pin: Dowel | None = Dowel()
    side: float = 3.5
    plate: Size = pm(1.250, .002)
    block: Size = pm(.875, .002)
    radial_position: float = .002        # Per drilled axis, relative to the base datum.
    drill_overshoot: float = .010        # Extra penetration beyond the + depth error.
    tap_lead: int = 5
    key_af: float = .3125
    key_reach: float = 1.25
    collar_diameter: float = .750
    # Temporary work stop above corner C. Min and max XYZ, fixed in the plate frame.
    stop: tuple = ((1.5625, 1., 1.325), (1.900, 1.5, 1.425))
    sequence: tuple = ("press", "lower", "A", "C", "B", "D")


def drawing():
    centers = ((-1.25, -1.25), (1.25, -1.25), (1.25, 1.25), (-1.25, 1.25))
    return Assembly(tuple(Station(name, xy, xy, xy) for name, xy in zip("ABCD", centers)))
