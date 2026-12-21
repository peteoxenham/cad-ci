"""Drawing A acceptance checks. Fixed requirements are independent of the proposed geometry."""
from dataclasses import asdict
from functools import partial
from hashlib import sha256
import json
from math import cos, dist, hypot, isfinite, radians, tan

from cad_ci import engineering as eng

PITCH = 1/16
MIN_ENGAGEMENT = 6*PITCH
END_SPACE = .040
BACK_WALL = .100
THREAD = "3/8-16 UNC RH"
PATTERN = dict(A=(-1.25, -1.25), B=(1.25, -1.25), C=(1.25, 1.25), D=(-1.25, 1.25))


def clean(value):
    # Inch inputs resolve to 0.00001 or coarser. Keep decimal boundaries stable.
    return round(value, 10)


def reading(number, **evidence):
    return eng.Reading(clean(number), "in", witness=evidence)


def condition(ok, reason, **evidence):
    return eng.Reading(1, "match", witness=evidence) if ok else eng.Violation(reason, evidence)


def rule(name, question, source, measure, follow, low=0, high=None, *, strict=False, unit="in"):
    return eng.Check(id=name, question=question, source="Keyed block A · " + source, measure=measure,
                     next_check=follow, unit=unit, minimum=low, maximum=high, strict=strict)


def tap_room(a, s):
    # The longest drill point and shallowest programmed tip leave the shortest cylinder.
    if s.point_angle.hi >= 180:
        raise ValueError("Expected an included drill point angle below 180 degrees")
    point = s.pilot.hi / (2*tan(radians(s.point_angle.lo/2)))
    cylinder = s.drill_to_tip.lo - point
    lead = max(5, a.tap_lead)*PITCH
    return reading(cylinder - s.last_full.hi - lead, point=point, cylinder=cylinder,
                   last_full=s.last_full.hi, lead=lead, pitch=PITCH)


def window(bounds):
    """Intersect the permissible settings and retain the two controlling stations."""
    low, low_at = max((lo, name) for name, (lo, _) in bounds.items())
    high, high_at = min((hi, name) for name, (_, hi) in bounds.items())
    return reading(high-low, minimum_nominal=clean(low), maximum_nominal=clean(high),
                   minimum_at=low_at, maximum_at=high_at, stations=bounds)


def drill_window(a):
    bounds = {}
    for s in a.stations:
        w = tap_room(a, s).witness
        low = s.last_full.hi + w["lead"] + END_SPACE + w["point"] + s.drill_to_tip.minus
        high = a.plate.lo - BACK_WALL - a.drill_overshoot - s.drill_to_tip.plus
        bounds[s.name] = (low, high)
    return window(bounds)


def length_window(a):
    # Solve the engagement and bottom constraints for nominal under-head
    # length, holding thread coverage and manufacturing allowances fixed.
    bounds = {}
    for s in a.stations:
        b = s.screw
        if b is None or b.full_from_seat is None or b.tip_loss is None:
            return eng.Unknown("Need screw and usable thread limits at " + s.name)
        thin, thick = a.block.lo-s.seat_depth.hi, a.block.hi-s.seat_depth.lo
        available = s.last_full.lo - max(b.full_from_seat-thin, s.entry_loss)
        if clean(available) < MIN_ENGAGEMENT:
            return eng.Violation("Not enough full tap thread at " + s.name, {"station": s.name})
        low = max(thick+s.entry_loss, b.full_from_seat) + MIN_ENGAGEMENT + b.tip_loss + b.length.minus
        high = thin + s.last_full.lo - PITCH - b.length.plus
        bounds[s.name] = (low, high)
    return window(bounds)


def engagement(a, s):
    bolt = s.screw
    if bolt.full_from_seat is None or bolt.tip_loss is None:
        return eng.Unknown("Missing full thread endpoints", {"station": s.name})
    # Depth measured downwards from the plate face. Intersect the usable intervals
    # at BOTH grip limits. The overlap of two translating intervals is smallest
    # at an endpoint. The short screw and shallow tap are adverse at either grip.
    first, last = bolt.full_from_seat, bolt.length.lo - bolt.tip_loss
    if first >= last or s.entry_loss >= s.last_full.lo:
        return reading(0, external=[first, last], internal=[s.entry_loss, s.last_full.lo])
    cases = []
    for grip in (a.block.lo - s.seat_depth.hi, a.block.hi - s.seat_depth.lo):
        start = max(first - grip, s.entry_loss)
        end = min(last - grip, s.last_full.lo)
        cases.append(dict(grip=grip, start=start, end=end, usable=max(0, end-start)))
    usable = min(c["usable"] for c in cases)
    return reading(usable, cases=cases, pitches=clean(usable/PITCH))


def screw_checks(a, s):
    bolt = s.screw
    prefix = s.name.lower() + "-"
    def check(name, question, source, measure, follow, *args, **kwargs):
        return rule(prefix + name, f"{s.name} · {question}", source, measure, follow, *args, **kwargs)

    def hardware():
        if bolt is None:
            return eng.Violation("Missing screw", {"station": s.name})
        correct = (bolt.sku == "91251A624" and bolt.thread == s.thread == THREAD
                   and bolt.length.nominal == 1 and bolt.diameter.nominal == .375
                   and bolt.hex_af == .3125 and s.washers == 0)
        return condition(correct, "Expected one 91251A624, matching RH tap and no washer",
                         sku=bolt.sku, tap=s.thread, screw=bolt.thread, washers=s.washers)

    yield check("hardware", "Is the specified screw installed directly in its matching thread?",
                "McMaster 91251A624, four identical screws", hardware,
                "Check the part number, length, diameter, pitch, hand, drive and washer count.", 1, unit="match")
    yield check("pilot-margin", "Is the cut-tap drill within the drawing band?", "5/16 drill ±0.001",
                lambda: reading(min(s.pilot.lo-.3115, .3135-s.pilot.hi), limits=[s.pilot.lo, s.pilot.hi]),
                "Check drill size and thread limits before tapping.")
    yield check("tap-room", "Can the tap make the requested full depth?",
                "Five lead pitches minimum plus 0.040 end space", partial(tap_room, a, s),
                "Use full-diameter drill depth. Check the tap lead and end geometry.", END_SPACE)
    yield check("back-wall", "Does the deepest drill leave a blind bottom?",
                "0.100 residual stock after overtravel",
                lambda: reading(a.plate.lo-s.drill_to_tip.hi-a.drill_overshoot,
                                stock=a.plate.lo, tip=s.drill_to_tip.hi, extra=a.drill_overshoot),
                "Check the tip datum, plate thickness and possible overshoot.", BACK_WALL)
    if bolt is None:
        return
    yield check("engagement", "Do six pitches of full thread overlap at both grip limits?",
                "Six usable pitches, excluding incomplete ends", partial(engagement, a, s),
                "Measure both threaded intervals. Check the grip and end allowances.", MIN_ENGAGEMENT)
    deepest = bolt.length.hi - (a.block.lo - s.seat_depth.hi)
    yield check("tip-room", "Does the screw stop before the incomplete tap threads?",
                "One pitch spare before the last full thread",
                lambda: reading(s.last_full.lo-deepest, tip=deepest, full_to=s.last_full.lo),
                "Check screw length, seat depth and full tap depth together.", PITCH)
    yield check("recess", "Is the head at or below the block top?", "No protrusion",
                lambda: reading(s.seat_depth.lo-bolt.height.hi, depth=s.seat_depth.lo, head=bolt.height.hi),
                "Check the head height and counterbore depth.")
    yield check("floor", "Is there stock beneath the counterbore?", "Minimum floor 0.250",
                lambda: reading(a.block.lo-s.seat_depth.hi), "Restore the block floor.", .250)
    bore_offset = dist(s.tap, s.bore) + 2*a.radial_position
    head_offset = dist(s.tap, s.counterbore) + 2*a.radial_position
    yield check("shank", "Can the shank enter on the tap axis?", "Worst radial passage",
                lambda: reading((s.thru.lo-bolt.diameter.hi)/2-bore_offset, offset=bore_offset),
                "Check the through-hole diameter and its true position.", strict=True)
    yield check("neck", "Can the under-head blend clear the through hole?", "Upper blend envelope",
                lambda: reading((s.thru.lo-bolt.neck_max)/2-bore_offset, offset=bore_offset),
                "Verify under-head fillet clearance or specify relief.", strict=True)
    yield check("head", "Can the head enter without rubbing?", "Worst radial passage",
                lambda: reading((s.recess.lo-bolt.head.hi)/2-head_offset, offset=head_offset),
                "Check the head envelope and the counterbore center independently.", strict=True)
    yield check("land", "Is there a continuous bearing ring around the through hole?",
                "0.030 minimum radial bearing land",
                lambda: reading((bolt.bearing_min-s.thru.hi)/2-bore_offset, offset=bore_offset),
                "Inspect the usable head face, through hole and flat seat.", .030)
    yield check("insertion", "Can the whole screw pass the work stop?", "Axial loading from above",
                partial(insertion, a, s), "Move the stop or change the assembly sequence.", strict=True)
    yield check("driver", "Can a straight 5/16 hex key reach the seated screw?",
                "Straight turning envelope and socket reach", partial(driver, a, s),
                "Check key size, stickout, shoulder and overhead access.", strict=True)


def stop_gap(a, xy, diameter, bottom, top):
    """Signed separation bound between a vertical cylinder and a box, in inches."""
    low, high = a.stop
    xy_distance = hypot(*(max(0, low[i]-p, p-high[i]) for i, p in enumerate(xy)))
    radial = xy_distance - a.radial_position - diameter/2
    return max(radial, bottom-high[2], low[2]-top)


def insertion(a, s):
    # The union of a cylinder translated along its own axis is a longer cylinder.
    # Sweep the head and shank separately so a stop beside the shank can clear it.
    b = s.screw
    loaded = a.block.hi + .050   # Tip staged clear of the top surface
    seat = a.block.lo - s.seat_depth.hi
    def gap(diameter, low, high):
        return stop_gap(a, s.tap, diameter, low, high)

    head = gap(b.head.hi, seat, loaded+b.length.hi+b.height.hi)
    shaft = gap(b.diameter.hi, seat-b.length.hi, loaded+b.length.hi)
    staged = min(gap(b.head.hi, loaded+b.length.lo, loaded+b.length.hi+b.height.hi),
                 gap(b.diameter.hi, loaded, loaded+b.length.hi))
    seated = gap(b.head.hi, seat, a.block.hi-s.seat_depth.lo+b.height.hi)
    return reading(min(head, shaft), head=head, shank=shaft, staged=staged, seated=seated, stop=a.stop)


def driver(a, s):
    if a.key_af != s.screw.hex_af:
        return eng.Violation("Wrong hex key", {"key": a.key_af, "socket": s.screw.hex_af})
    # A turning hex sweeps its corners. Allow up to 0.210 of socket entry.
    diameter = a.key_af / cos(radians(30))
    depth = s.seat_depth.hi - s.screw.height.lo + .210
    bottom = a.block.lo - depth
    pocket = (s.recess.lo - diameter)/2 - dist(s.tap, s.counterbore) - 2*a.radial_position
    side = stop_gap(a, s.tap, diameter, bottom, a.stop[1][2]+a.key_reach)
    shoulder = bottom + a.key_reach
    # This holder is wider than the recess. It must stay above the block,
    # but only the stations beside the stop need to clear its top as well.
    if a.collar_diameter <= s.recess.hi:
        return eng.Unknown("Check the smaller holder inside the recess")
    collar = stop_gap(a, s.tap, a.collar_diameter, shoulder, max(shoulder, a.stop[1][2])+1)
    reach = a.key_reach - depth
    return reading(min(side, pocket, reach, collar), side=side, pocket=pocket, reach=reach, collar=collar)


def quarter_turn(point, turns):
    x, y = point
    for _ in range(turns):
        x, y = -y, x
    return x, y


def keying(a):
    """Require solid material over the pin in each wrong square registration."""
    pin = a.pin
    if any(s.screw is None for s in a.stations):
        return eng.Unknown("Need all four screws to bound float")
    # With all screws engaged, each nominal corner can move by at most the
    # clearance radius plus location errors. A point inside the four corners
    # is their convex combination. The same displacement bound applies to it,
    # including any small yaw allowed by screw float.
    shift = max(dist(s.tap, PATTERN[s.name]) + dist(s.bore, PATTERN[s.name])
                + max(0, (s.thru.hi-s.screw.diameter.lo)/2) for s in a.stations)
    shift += 2*a.radial_position
    if any(max(map(abs, xy)) > 1.25 for xy in (pin.slip_at, pin.press_at)):
        return eng.Unknown("Key outside the screw pattern", {"receiver": pin.slip_at})
    cases = {}
    for inverted in (False, True):
        for turn in range(4):
            if not inverted and not turn:
                continue
            def opening(xy, radius, tolerance):
                x, y = xy
                center = quarter_turn((x, -y if inverted else y), turn)
                return dist(pin.press_at, center) - radius - tolerance

            # Inversion exposes the counterbores. The dowel pocket is blind.
            gaps = {}
            for s in a.stations:
                center, size = (s.counterbore, s.recess) if inverted else (s.bore, s.thru)
                tolerance = dist(center, PATTERN[s.name]) + a.radial_position
                gaps[s.name] = opening(PATTERN[s.name], size.hi/2, tolerance)
            if not inverted:
                gaps["socket"] = opening(pin.slip_at, pin.slip.hi/2, pin.radial_position)
            # Apply the motion bound to the dowel center, also inside the pattern.
            gaps["edge"] = a.side/2 - max(map(abs, pin.press_at))
            margin = min(gaps.values()) - shift - pin.radial_position - pin.diameter.hi/2
            tag = ("inverted-" if inverted else "upright-") + str(90*turn)
            cases[tag] = dict(margin=clean(margin), nearest=min(gaps, key=gaps.get))
    return reading(min(c["margin"] for c in cases.values()), poses=cases, allowed_motion=shift)


def pin_checks(a):
    p = a.pin
    if p is None:
        return
    low, high = p.length.lo-p.insertion.hi, p.length.hi-p.insertion.lo
    press_min, press_max = p.diameter.lo-p.press.hi, p.diameter.hi-p.press.lo
    slip_min, slip_max = p.slip.lo-p.diameter.hi, p.slip.hi-p.diameter.lo
    offset = dist(p.press_at, p.slip_at) + 2*p.radial_position
    yield rule("press-min", "Does the smallest pin still have interference in the largest plate bore?",
               "Minimum diametral interference", lambda: reading(press_min),
               "Measure the pin lot and largest seat.", .0001)
    yield rule("press-max", "Is interference limited at the tightest fit?",
               "Maximum diametral interference", lambda: reading(press_max),
               "Check the smallest seat and largest pin.", None, .0004)
    yield rule("slip", "Can the block slide over the fixed pin at worst position?",
               "Minimum residual radial clearance",
               lambda: reading(slip_min/2-offset, diametral=slip_min, axis_offset=offset),
               "Check both centers, position zones and minimum bore.", .00025)
    yield rule("slip-max", "Is play limited with the smallest pin?", "Maximum diametral clearance",
               lambda: reading(slip_max), "Inspect the largest receiver and pin lot.", None, .0025)
    yield rule("pin-end", "Can the block seat without bottoming on the pin?",
               "Minimum end space in blind receiver",
               lambda: reading(p.socket_depth.lo-high, projection=high),
               "Check pin insertion and full-diameter socket depth.", .030)
    yield rule("pin-roof", "Is the top of the receiver closed?", "Minimum remaining roof",
               lambda: reading(a.block.lo-p.socket_depth.hi), "Inspect the blind socket roof.", .100)
    yield rule("pin-land", "Does the pin have a full diameter of land on both sides?",
               "Minimum straight land, discount 0.015 at each bore mouth",
               lambda: reading(min(p.insertion.lo, a.plate.lo, low)-p.end_allowance-.015,
                               insertion=p.insertion.lo, projection=low),
               "Check straight pin length, end shapes and insertion depth.", .250)
    yield rule("keying", "Does the pin reject every other square registration?",
               "All quarter turns and inverted faces with screw float", partial(keying, a),
               "Move both pin centers off-axis and away from every alternate opening.", strict=True)


def web(a):
    """Conservative XY projections of all cuts, including the complete counterbores."""
    p = a.pin
    cases = []
    for part in ("plate", "block"):
        center, size = (p.press_at, p.press) if part == "plate" else (p.slip_at, p.slip)
        holes = [("pin", center, size.hi/2 + p.radial_position)]
        for s in a.stations:
            if part == "plate":
                center, radius = s.tap, max(.375, s.pilot.hi)/2
            else:
                center = s.counterbore
                radius = max(s.recess.hi/2, dist(s.bore, center) + s.thru.hi/2)
            holes.append((s.name, center, radius + a.radial_position))
        for i, (name, center, radius) in enumerate(holes):
            edge = a.side/2 - max(map(abs, center)) - radius
            cases.append((edge, part, name, "edge"))
            for other, xy, r in holes[:i]:
                cases.append((dist(center, xy)-radius-r, part, name, other))
    gap, part, a_name, b_name = min(cases)
    return reading(gap, part=part, pair=[a_name, b_name])


def layout(a):
    """Require a complete bill and unambiguous coverage before evaluating stations."""
    names = [s.name for s in a.stations]
    if sorted(names) != sorted(PATTERN):
        return eng.Violation("Expected stations A, B, C and D once each", {"stations": names})
    if a.pin is None or a.pin.sku != "98381A540":
        return eng.Violation("Expected one 98381A540 pin")
    return condition(all(s.screw is not None and s.screw == a.stations[0].screw for s in a.stations),
                     "Four identical screws required", stations=names)


def check_inputs(a):
    """Refuse invalid evidence before taking minima that might hide a bad value."""
    def finite(values):
        if not all(type(v) in (int, float) and isfinite(v) for v in values):
            raise ValueError("Invalid numeric evidence")

    def point(xy):
        if len(xy) != 2:
            raise ValueError("Expected XY center")
        finite(xy)

    def nonnegative(*values):
        finite(values)
        if min(values) < 0:
            raise ValueError("Negative allowance")

    nonnegative(a.radial_position, a.drill_overshoot, a.key_af, a.key_reach, a.collar_diameter, a.side)
    if type(a.tap_lead) is not int or a.tap_lead < 0:
        raise ValueError("Invalid lead count")
    low, high = a.stop
    finite((*low, *high))
    if (len(low) != 3 or len(high) != 3 or low[2] <= a.block.hi
            or any(x >= y for x, y in zip(low, high))):
        raise ValueError("Expected a work stop above the assembled block")
    if a.pin:
        point(a.pin.press_at)
        point(a.pin.slip_at)
        nonnegative(a.pin.radial_position, a.pin.end_allowance)
    for s in a.stations:
        for center in (s.tap, s.bore, s.counterbore):
            point(center)
        nonnegative(s.entry_loss)
        if type(s.washers) is not int or s.washers < 0:
            raise ValueError("Invalid washer count")
        if s.screw:
            b = s.screw
            nonnegative(b.neck_max, b.bearing_min, b.hex_af)
            nonnegative(*(v for v in (b.full_from_seat, b.tip_loss, 0) if v is not None))


def checks(a):
    yield rule("layout", "Are all stations, screws and the pin accounted for?", "Parts list",
               partial(layout, a), "Reconcile the pattern, pin and four identical screws.", 1, unit="match")
    if sorted(s.name for s in a.stations) != sorted(PATTERN):
        return
    yield rule("pattern", "Do the nominal axes match the square 2.500 pattern?", "Drawing center coordinates",
               lambda: reading(max(dist(xy, PATTERN[s.name]) for s in a.stations
                                   for xy in (s.tap, s.bore, s.counterbore))),
               "Compare each nominal center with the pattern datum.", None, 0)
    if a.pin:
        yield rule("web", "Is there stock around every cut?", "Minimum radial edge and inter-hole web",
                   partial(web, a), "Check edge breakouts, adjacent bores and the pin location.", .125)
    yield rule("sequence", "Is the pin pressed first, followed by the block, then all four screws?",
               "Assembly sequence",
               lambda: condition(a.sequence[:2] == ("press", "lower") and sorted(a.sequence[2:]) == sorted(PATTERN),
                                 "Wrong sequence or missing operation", steps=a.sequence),
               "Press the pin into the bare plate before lowering the block.", 1, unit="match")
    yield rule("drill-window", "Can one tip-depth setting satisfy all four stations?",
               "Common drill interval with the specified process limits", partial(drill_window, a),
               "Reconcile stock, lead length and depth control before changing the setting.")
    yield rule("length-window", "Can one nominal length satisfy all four axial stacks?",
               "Common length interval at fixed thread and length allowances", partial(length_window, a),
               "Reconcile grip and thread limits before selecting another length.")
    for s in a.stations:
        yield from screw_checks(a, s)
    yield from pin_checks(a)


def evaluate(assembly):
    check_inputs(assembly)
    data = json.dumps(asdict(assembly), sort_keys=True, allow_nan=False).encode()
    return eng.run(checks(assembly), inputs=dict(drawing="Keyed block A", units="in",
                                                  assembly_sha256=sha256(data).hexdigest()))
