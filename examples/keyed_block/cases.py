"""Change proposed hardware, tolerances, placement or access while keeping the rules fixed."""
from dataclasses import replace

from .drawing import Size, drawing, pm


def examples():
    a = drawing()
    c = a.stations[2]

    def corner(**changes):
        return replace(a, stations=(*a.stations[:2], replace(c, **changes), a.stations[3]))

    def screws(**changes):
        bolt = replace(c.screw, **changes)
        return replace(a, stations=tuple(replace(s, screw=bolt) for s in a.stations))

    def pin(**changes):
        return replace(a, pin=replace(a.pin, **changes))

    return {
        "good": a,
        "shallow-drill": corner(drill_to_tip=pm(1.0625, .005)),
        "overtravel": replace(a, drill_overshoot=.025),
        "thin-plate": replace(a, plate=pm(1.225, .002)),
        "thick-block": replace(a, block=pm(.9375, .002)),
        "short": screws(length=Size(.875, .030), sku="91251A623"),
        "long": screws(length=Size(1.125, .040), sku="91251A588"),
        "bottom": corner(last_full=pm(.5625, .005)),
        "shoulder": screws(full_from_seat=.750),
        "unknown": screws(tip_loss=None),
        "proud": corner(seat_depth=pm(.375, .002)),
        "tight-head": corner(recess=Size(.575)),
        "tight-neck": corner(thru=Size(.40625)),
        "offset-bore": corner(bore=(1.28, 1.25)),
        "thin-seat": corner(thru=Size(.500)),
        "wrong-thread": corner(thread="3/8-24 UNF RH"),
        "washer": corner(washers=1),
        "mixed": corner(screw=replace(c.screw, sku="substitute")),
        "missing": corner(screw=None),
        "loose-pin": pin(press=pm(.2502, .0001)),
        "tight-pin": pin(press=pm(.2497, .0001)),
        "mislocated": pin(slip_at=(.7505, .375)),
        "pin-bottom": pin(socket_depth=pm(.375, .003)),
        "missing-pin": replace(a, pin=None),
        "centered": pin(press_at=(0., 0.), slip_at=(0., 0.)),
        "blocked": replace(a, stop=((1.5, 1., 1.325), a.stop[1])),
        "short-key": replace(a, key_reach=.250),
        "collar": replace(a, key_reach=.500),
        "out-of-order": replace(a, sequence=("lower", "press", "A", "C", "B", "D")),
    }
