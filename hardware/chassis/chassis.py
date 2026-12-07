#!/usr/bin/env python3
"""
Parametric two-deck acrylic chassis for the ESP32 4WD robot.

    Maker-ESP32 v1.7x board  +  4x JGA25-371 motors in L-brackets  +  65 mm wheels

One description of every plate feeds all outputs, so the laser files, the
paper template and the 3D model can never disagree:

    out/bottom_plate.dxf / .svg     laser-cut files (layer CUT = red, ENGRAVE = blue)
    out/top_plate.dxf / .svg
    out/fit_test_coupon.dxf / .svg  small test piece - cut this first
    out/print_template_1to1.pdf     print at 100 % to check holes on paper
    out/chassis_assembly.step       full 3D assembly (open in any CAD tool)
    out/chassis_assembly.glb        same, for viewer.html (interactive 3D in a browser)
    out/side_panel.stl / .step      3D-printed deck side panel (print two)
    out/insert_test.stl             heat-set insert hole test - print this first

The script also builds simplified 3D models of the motors, brackets, wheels,
battery, side panels (or standoffs) and board and FAILS if any two parts collide or a
clearance rule is broken. Change a parameter, re-run, and it re-checks.

Usage:  pip install -r requirements.txt && python chassis.py

Coordinates: origin at the centre of the bottom plate's underside,
+X = right, +Y = forward, +Z = up. All dimensions in mm.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

# =============================================================================
# Parameters
# =============================================================================
ACRYLIC_T = 6.35          # sheet thickness: 1/4" cast acrylic
PLATE_W = 160.0           # plate width (X); bracket faces sit flush with the sides
PLATE_L = 200.0           # plate length (Y)
CORNER_R = 8.0
WHEELBASE = 100.0         # front-to-rear axle distance (chosen with `python chassis.py --sweep`)
STANDOFF_H = 40.0         # gap between the decks (room to plug wires into the board)
BOARD_STANDOFF_H = 10.0   # nylon M3 standoffs under the Maker-ESP32
M3_CLEAR = 3.3            # M3 clearance hole (3.2-3.4 typical; see fit coupon)

# Screw lengths follow the sheet thickness (smallest common M3 length that is long enough)
M3_LENGTHS = (6, 8, 10, 12, 14, 16, 20, 25)
M3_NUT_H = 2.4


def m3_length(minimum):
    return next(l for l in M3_LENGTHS if l >= minimum)


# JGA25 25 mm L-bracket, per the bracket's listing (as corrected in the SolidCraft
# model, adamivie/jetson-ugv-chassis esp32_bot @ b0c8823): 26 x 31 x 33.3 with a
# rounded end, 10 mm centre holes, flange M3 holes on a 16 mm square centred on
# the flange. (An earlier TechMakers drawing gave 14 x 16 mm rows - verify yours
# with the fit coupon.)
BRK_FACE_W = 26.0         # bracket width (along Y)
BRK_FACE_H = 33.3         # face height incl. flange thickness
BRK_T = 3.3               # bracket sheet-metal thickness
BRK_AXIS_FROM_FLANGE = 20.75  # motor axis to flange outer surface
BRK_FLANGE_DEPTH = 31.0   # flange length from face outer surface (along X)
BRK_HOLE_SQUARE = 16.0    # flange M3 holes: 16 x 16 mm square, centred on the flange
BRK_HOLE_ROWS = (BRK_FLANGE_DEPTH / 2 - BRK_HOLE_SQUARE / 2,   # rows measured inward from the
                 BRK_FLANGE_DEPTH / 2 + BRK_HOLE_SQUARE / 2)   # face outer surface: 7.5, 23.5
BRK_HOLE_SPACING = BRK_HOLE_SQUARE  # flange hole columns (along Y)
BRK_CENTER_HOLE_D = 10.0  # shaft hole in the face and centre hole in the flange
BRK_FACE_SCREW_SPACING = 17.0  # gearbox face M3 holes, centre to centre
BRK_SLOT_EXTRA = 3.0      # slots elongated by this much along X for tolerance
# bracket to plate: through the plate and flange, a nylock nut, and 1 mm of thread showing
BRK_SCREW_L = m3_length(ACRYLIC_T + BRK_T + M3_NUT_H + 1.0)
# into a standoff / nylon standoff: through the plate plus >= 3.5 mm of thread engagement
PLATE_SCREW_L = m3_length(ACRYLIC_T + 3.5)

# What holds the two decks apart:
#   "panels":    two 3D-printed side panels with M3 heat-set inserts. A wall
#                resists racking (the decks shearing sideways in a bump) far
#                better than posts, the inserts give metal threads, and the
#                panel also replaces the nuts on the outer motor-bracket screws.
#   "standoffs": six M3 x 40 female-female hex standoffs.
# Both use the same holes in the plates, so plates cut for one work with the other.
DECK_SUPPORT = "panels"
PANEL_COLOUR = (0.95, 0.45, 0.1, 1.0)
PANEL_T = 5.0               # wall thickness (X)
PANEL_OUTER_INSET = 2.0     # outer face this far inside the plate edge
PANEL_BOSS_D = 9.0          # round boss around each insert (>= 2.2 mm of plastic around the hole)
PANEL_BRACKET_BOSS_H = 11.0 # bracket-screw bosses only reach this far up (keeps the top deck's grid free)
PANEL_RAIL = 6.0            # solid band along the top and bottom edges
PANEL_WEB = 2.5             # solid wall either side of a boss before a window starts
PANEL_WINDOW_MIN = 12.0     # narrower gaps stay solid
PANEL_WINDOW_R = 4.0
# M3 x 5.7 mm heat-set inserts (the common "standard" size: Ruthex RX-M3x5.7,
# CNC Kitchen M3 standard, 4.6 mm knurl). Hole per the maker; print
# insert_test.stl to confirm it for your printer and filament.
INSERT_L = 5.7
INSERT_OD = 4.6
INSERT_HOLE_D = 4.0
INSERT_HOLE_DEPTH = INSERT_L + 2.0  # room for displaced plastic and the screw tip
INSERT_G = 0.5
PANEL_DENSITY = 1.27e-3     # PETG, g/mm^3 (PLA 1.24, ASA 1.07)
PANEL_FILL = 0.85           # thin walls print nearly solid with 4 perimeters
# deck screws: through the plate into the insert, a little short of its full length
PANEL_SCREW_L = m3_length(ACRYLIC_T + INSERT_L - 0.5)
# outer motor-bracket screws: up through flange and plate into the panel's insert
BRK_PANEL_SCREW_L = m3_length(BRK_T + ACRYLIC_T + INSERT_L - 0.5)

# JGA25-371 1:9.6 gearmotor (listing images)
GEARBOX_D, GEARBOX_L = 25.0, 17.5
MOTOR_D, MOTOR_L = 24.4, 31.0
ENCODER_L = 5.0           # encoder disc incl. PCB
CONNECTOR = (8.0, 14.0, 7.0)  # 6-pin header box: along X, along Y, height above can
PLUG_H = 10.0             # mating plug + wire bend above the header (needs the wire slot)
MOTOR_END_GAP_MIN = 12.0  # free space between opposing motor ends (power tabs, wires)
WHEEL_D, WHEEL_W = 65.0, 27.0   # kit drawing
WHEEL_GAP = 6.75          # bracket face outer surface -> tyre inner face (kit drawing: coupling collar + 0.5)

# Maker-ESP32 v1.7x (from the board's official STEP model).
# Mounted on the LOWER deck, centred between the axles, long side across the
# robot (along X), so motor and encoder wires come straight up through the
# wire slots next to it. The DC-jack end faces the left side, next to the
# battery-lead slot; the micro-USB port is on the opposite (right) end.
BOARD_W, BOARD_L, BOARD_T = 56.0, 80.0, 1.6   # BOARD_L runs along X
BOARD_HOLES = [(4, 4), (4, 52), (76, 4), (76, 52)]  # (along length, along width) from corner
BOARD_HOLE_D = M3_CLEAR   # board holes are 4.65; M3 nylon screws are plenty
BOARD_COMPONENT_H = 20.0  # tallest parts incl. Dupont plugs on the headers (clearance checks)
DC_JACK_SIDE = -1         # -1: DC jack faces the robot's left side, +1: right
# Micro-USB port (board STEP model): faces the end opposite the DC jack, centred
# this far across the board (Y) and above the board's top surface.
BOARD_USB_Y, BOARD_USB_Z = -16.7, 1.3
USB_PLUG = (13.0, 10.0)     # room for a plug's moulded body: width (Y), height (Z) - generous

# Battery: 3S 2200 mAh LiPo (~105 x 34 x 26 mm).
#   "under": strapped beneath the lower deck between the axles (lowest centre of gravity)
#   "top":   strapped on the top deck (easiest to swap, higher centre of gravity)
BATTERY_MOUNT = "under"
BATTERY = (105.0, 34.0, 26.0)   # length, width, height
STRAP_W = 20.0            # hook-and-loop strap width
STRAP_SLOT_LEN = STRAP_W + 2.0
STRAP_SLOT_W = 3.5
STRAP_OFFSET = 20.0       # strap centres at +/- this along the battery's length

# Sensors (from the SolidCraft model, adamivie/jetson-ugv-chassis esp32_bot @ b0c8823).
# Generic modules; the breakout boards sit on printed carriers that use existing
# holes, so only the parts below put new holes into the acrylic.
SENSORS = True
LD06_HOLES = ((-14.1, 14.1), (14.1, -14.1))  # LD06 lidar, top deck centre: diagonal of a 28.2 mm square
LD06_HOLE_D = 2.8                            # M2.5
LD06_BASE, LD06_BASE_H = 38.59, 20.7         # datasheet drawing
LD06_HEAD_D, LD06_HEAD_H = 35.29, 12.6
CLIFF_X = PLATE_W / 2 - 25.0     # two VL53L0X (GY-530) cliff sensors under the front corners
CLIFF_Y = PLATE_L / 2 - 20.0
CLIFF_HOLE_SPACING = 19.3        # one seller listing - check your module
CLIFF_SLOT_EXTRA = 2.0           # so slotted +/-1 mm to fit other GY-530 variants
CLIFF_STANDOFF_H = 6.0
INA_HOLES = ((-66.0, 24.0), (-44.0, 24.0))   # INA226 (CJMCU-226) printed carrier beside the power slot
IMU_XY = (0.0, -60.0)            # BNO085 on a printed carrier using top-grid holes (+/-10, -60)
FRONT_TOF_HOLES_X = 20.0         # VL53L5CX bracket uses the front accessory holes (+/-20, PL/2 - 8)

GROUND_CLEARANCE_MIN = 10.0
WHEEL_TO_WHEEL_MIN = 10.0     # gap between front and rear tyres

# Physics (used for the wheelbase / stability checks and `--sweep`)
TYRE_MU = 0.8                 # rubber on smooth floor ~0.7-1.0; carpet lower
MOTOR_STALL_KGCM = 0.9        # listing table, 1:9.6 ratio (24 V table; treat as an estimate)
MOTOR_RATED_KGCM = 0.2
# Spin-in-place torque must stay below this fraction of stall. 0.5 is the
# comfortable target; it was raised to 0.6 when the owner chose 1/4" plates for
# both decks (~1.54 kg, ~55 % of stall): turning in place works but loads the
# 1:9.6 motors harder. A 1:21.3 gearbox would roughly halve that.
TURN_TORQUE_MAX_FRACTION = 0.6
TIP_MARGIN_MIN = 1.0          # tip-over acceleration / sliding acceleration (>1: slides before it tips)
# Part masses in grams (acrylic is computed from its volume)
MASSES_G = {
    "motor": 100.0,           # JGA25-371 with encoder, typical
    "wheel": 45.0,            # 65 mm wheel + coupling
    "bracket_screws": 8.0,
    "bracket": 15.0,
    "standoff": 4.0,          # M3 x 40 brass hex (DECK_SUPPORT = "standoffs")
    "battery": 185.0,         # 3S 2200 mAh LiPo
    "maker_esp32": 35.0,
    "board_components": 0.0,  # included in maker_esp32
    "board_standoff": 1.0,
    "strap": 5.0,
    "sensor_ld06": 42.0,
    "sensor_front_tof": 10.0,     # printed bracket + VL53L5CX board
    "sensor_cliff": 3.0,
    "sensor_imu": 8.0,            # carrier + BNO085
    "sensor_ina": 8.0,            # carrier + INA226
}
ACRYLIC_DENSITY = 1.19e-3     # g/mm^3
WIRING_G = 50.0               # wires, screws, ties - lumped at the deck centre

# =============================================================================
# 2D feature model (single source for DXF, SVG, PDF and 3D)
# =============================================================================
CUT, ENGRAVE = "CUT", "ENGRAVE"


@dataclass
class Circle:
    x: float
    y: float
    d: float
    layer: str = CUT


@dataclass
class Slot:  # stadium between two centres
    x: float
    y: float
    length: float  # centre-to-centre distance
    width: float
    angle: float = 0.0  # degrees, 0 = along X
    layer: str = CUT


@dataclass
class RRect:
    x: float
    y: float
    w: float
    h: float
    r: float
    layer: str = CUT


@dataclass
class Polyline:
    points: list
    closed: bool = False
    layer: str = ENGRAVE


@dataclass
class Plate:
    name: str
    w: float
    h: float
    r: float
    features: list = field(default_factory=list)

    def add(self, *f):
        self.features.extend(f)


def motor_positions():
    """(side, y) for each motor: side = -1 left, +1 right."""
    return [(s, y) for y in (WHEELBASE / 2, -WHEELBASE / 2) for s in (-1, 1)]


def motor_inner_end_x():
    """|x| of the encoder end of each motor."""
    return PLATE_W / 2 - BRK_T - GEARBOX_L - MOTOR_L - ENCODER_L


def wire_slot_x_range():
    """|x| range of the wire slot above one motor's encoder plug."""
    return motor_inner_end_x() - 3.0, motor_inner_end_x() + CONNECTOR[0] + 0.5 + 3.0


def track_width():
    return PLATE_W + 2 * (WHEEL_GAP + WHEEL_W / 2)


def standoff_positions():
    xs = PLATE_W / 2 - 8.0
    ys = PLATE_L / 2 - 8.0
    return [(sx * xs, sy * ys) for sx in (-1, 1) for sy in (-1, 1)] + [(-xs, 0.0), (xs, 0.0)]


def panel_x_faces():
    """(|x| of the inner face, |x| of the outer face) of a side panel's wall."""
    x_out = PLATE_W / 2 - PANEL_OUTER_INSET
    return x_out - PANEL_T, x_out


def panel_deck_inserts(side):
    """(x, y) of the full-height bosses: deck screws into inserts at both ends."""
    return [(x, y) for x, y in standoff_positions() if x * side > 0]


def panel_bracket_inserts(side):
    """(x, y) of the outer-row motor-bracket screws, which go into inserts in the
    panel instead of nuts."""
    x = side * (PLATE_W / 2 - min(BRK_HOLE_ROWS))
    return [(x, y + dy) for s, y in motor_positions() if s == side
            for dy in (-BRK_HOLE_SPACING / 2, BRK_HOLE_SPACING / 2)]


def panel_windows(side=1):
    """(y0, y1) of the openings in a panel (cable access, USB plug, less plastic)."""
    posts = sorted(y for _, y in panel_deck_inserts(side) + panel_bracket_inserts(side))
    web = PANEL_BOSS_D / 2 + PANEL_WEB
    return [(a + web, b - web) for a, b in zip(posts, posts[1:]) if (b - web) - (a + web) >= PANEL_WINDOW_MIN]


def side_panel_solid(side):
    """One side panel in robot coordinates (side -1 left, +1 right). The two
    panels are identical parts: the design is symmetric front-to-back."""
    import cadquery as cq

    x_in, x_out = panel_x_faces()
    h = STANDOFF_H
    deck = panel_deck_inserts(1)
    brk = panel_bracket_inserts(1)
    y_end = max(abs(y) for _, y in deck)
    solid = cq.Workplane("XY").box(x_out - x_in, 2 * y_end, h, centered=(False, True, False)).translate((x_in, 0, 0))
    for x, y in deck:
        solid = solid.union(cq.Workplane("XY").center(x, y).circle(PANEL_BOSS_D / 2).extrude(h))
    for x, y in brk:
        boss = cq.Workplane("XY").center(x, y).circle(PANEL_BOSS_D / 2).extrude(PANEL_BRACKET_BOSS_H)
        solid = solid.union(boss.intersect(  # never past the outer face
            cq.Workplane("XY").box(100, 100, h, centered=(False, True, False)).translate((x_out - 100, y, 0))))
    for y0, y1 in panel_windows(1):
        zc = h / 2
        win = (cq.Workplane("YZ").workplane(offset=x_in - 10).center((y0 + y1) / 2, zc)
               .sketch().rect(y1 - y0, h - 2 * PANEL_RAIL).vertices().fillet(PANEL_WINDOW_R).finalize()
               .extrude(x_out - x_in + 20))
        solid = solid.cut(win)
    for x, y in deck:  # inserts from both ends
        for z0 in (-0.01, h - INSERT_HOLE_DEPTH):
            solid = solid.cut(cq.Workplane("XY").workplane(offset=z0).center(x, y)
                              .circle(INSERT_HOLE_D / 2).extrude(INSERT_HOLE_DEPTH + 0.01))
    for x, y in brk:  # inserts from below only
        solid = solid.cut(cq.Workplane("XY").workplane(offset=-0.01).center(x, y)
                          .circle(INSERT_HOLE_D / 2).extrude(INSERT_HOLE_DEPTH + 0.01))
    solid = solid.translate((0, 0, ACRYLIC_T))
    if side < 0:
        solid = solid.mirror("YZ")
    return solid


def side_panel_for_printing():
    """The panel lying on its outer face (flat on the bed, no supports): the
    wall's layers then run along the decks, so racking loads stay inside
    layers, and each insert is gripped by many layers along its length."""
    import cadquery as cq

    _, x_out = panel_x_faces()
    p = side_panel_solid(1).rotate((0, 0, 0), (0, 1, 0), 90)  # (x, y, z) -> (z, y, -x)
    bb = p.val().BoundingBox()
    return p.translate((-(bb.xmin + bb.xmax) / 2, 0, -bb.zmin))


def insert_test_piece():
    """Prints in a few minutes: three insert holes (-0.2 / nominal / +0.2 mm),
    in the same orientation and height above the bed as the panel's, marked
    with 1, 2 and 3 notches. Press inserts into all three, then use the hole
    size where the insert went in straight and holds best."""
    import cadquery as cq

    _, x_out = panel_x_faces()
    hole_z = x_out - (PLATE_W / 2 - min(BRK_HOLE_ROWS))  # bracket insert: the closest to the bed
    length, depth, height = 42.0, INSERT_HOLE_DEPTH + 4.0, hole_z + PANEL_BOSS_D / 2
    block = cq.Workplane("XY").box(length, depth, height, centered=(True, False, False))
    for i, d in enumerate((INSERT_HOLE_D - 0.2, INSERT_HOLE_D, INSERT_HOLE_D + 0.2)):
        x = (i - 1) * 13.0
        block = block.cut(cq.Workplane("XZ").workplane(offset=0.01).center(x, hole_z)
                          .circle(d / 2).extrude(-INSERT_HOLE_DEPTH - 0.01))
        for k in range(i + 1):  # notches on the top edge identify the hole
            nx = x + (k - i / 2) * 2.5
            block = block.cut(cq.Workplane("XY").box(1.0, 2.0, 1.2).translate((nx, 1.0, height - 0.6)))
    return block


def board_hole_positions():
    """Board centred on the lower deck, long side along X."""
    return [(-BOARD_L / 2 + along, -BOARD_W / 2 + across) for along, across in BOARD_HOLES]


def battery_footprint():
    """(size_x, size_y) of the battery on its deck."""
    length, width, _ = BATTERY
    return (length, width) if BATTERY_MOUNT == "under" else (width, length)


def strap_slots():
    """(x, y, w, h) of each strap slot: a pair either side of the battery for each strap.
    Under the deck the battery lies across the robot (straps run front-back);
    on the top deck it lies lengthways (straps run left-right)."""
    sx, sy = battery_footprint()
    out = []
    for k in (-1, 1):
        if BATTERY_MOUNT == "under":
            for side in (-1, 1):
                out.append((k * STRAP_OFFSET, side * (sy / 2 + 3.0 + STRAP_SLOT_W / 2), STRAP_SLOT_LEN, STRAP_SLOT_W))
        else:
            for side in (-1, 1):
                out.append((side * (sx / 2 + 3.0 + STRAP_SLOT_W / 2), k * STRAP_OFFSET, STRAP_SLOT_W, STRAP_SLOT_LEN))
    return out


def power_slot():
    """(x, y, w, h): battery lead up to the board's DC jack."""
    return (DC_JACK_SIDE * (BOARD_L / 2 + 12.0), 0.0, 10.0, 24.0)


def zip_tie_pair(x, y, angle=0.0):
    """Two small slots for a 3-4 mm cable tie, centred on (x, y)."""
    a = math.radians(angle)
    dx, dy = -math.sin(a) * 4.0, math.cos(a) * 4.0
    return [Slot(x + dx, y + dy, 1.5, 3.0, angle), Slot(x - dx, y - dy, 1.5, 3.0, angle)]


def front_arrow(x0, y0):
    """Engraved arrow pointing forward, centred on (x0, y0), 20 mm tall."""
    pts = [(-8, 0), (0, 10), (8, 0), (3, 0), (3, -10), (-3, -10), (-3, 0)]
    return Polyline([(x0 + x, y0 + y) for x, y in pts], True)


def make_bottom_plate() -> Plate:
    p = Plate("bottom_plate", PLATE_W, PLATE_L, CORNER_R)
    # Motor brackets (flange on the underside, face flush with the plate edge)
    for side, y in motor_positions():
        for row in BRK_HOLE_ROWS:
            x = side * (PLATE_W / 2 - row)
            for dy in (-BRK_HOLE_SPACING / 2, BRK_HOLE_SPACING / 2):
                p.add(Slot(x, y + dy, BRK_SLOT_EXTRA, M3_CLEAR, 0.0))
    # Wire pass-throughs directly above each motor's encoder plug. Split left /
    # right so the centre stays solid and the battery can sit over the axles.
    x_in, x_out = wire_slot_x_range()
    for y in (WHEELBASE / 2, -WHEELBASE / 2):
        for sx in (-1, 1):
            p.add(RRect(sx * (x_in + x_out) / 2, y, x_out - x_in, CONNECTOR[1] + 6.0, 4.0))
            p.add(*zip_tie_pair(sx * (x_out + 6.0), y, 0.0))
    # Controller board (nylon standoffs) and the battery-lead slot beside its DC jack
    for x, y in board_hole_positions():
        p.add(Circle(x, y, BOARD_HOLE_D))
    if BATTERY_MOUNT == "under":
        x, y, w, h = power_slot()
        p.add(RRect(x, y, w, h, 4.0))
        for x, y, w, h in strap_slots():
            p.add(RRect(x, y, w, h, min(w, h) / 2 - 0.01))
    # Deck standoffs
    for x, y in standoff_positions():
        p.add(Circle(x, y, M3_CLEAR))
    # Accessory holes front & rear (bumper, line sensor, caster...)
    for y in (PLATE_L / 2 - 8.0, -PLATE_L / 2 + 8.0):
        for x in (-40.0, -20.0, 0.0, 20.0, 40.0):
            p.add(Circle(x, y, M3_CLEAR))
    if SENSORS:
        # cliff sensors (slotted along X for module-to-module variation) and the INA226 carrier
        for sx in (-1, 1):
            for dx in (-CLIFF_HOLE_SPACING / 2, CLIFF_HOLE_SPACING / 2):
                p.add(Slot(sx * CLIFF_X + dx, CLIFF_Y, CLIFF_SLOT_EXTRA, M3_CLEAR, 0.0))
        for x, y in INA_HOLES:
            p.add(Circle(x, y, M3_CLEAR))
    # Visible beside the board, clear of every cut-out (checked in run_checks)
    p.add(front_arrow(-DC_JACK_SIDE * 58.0, 18.0))
    return p


def make_top_plate() -> Plate:
    """Accessory deck: M3 grid for sensors, cable slots down to the board,
    and the battery bay when BATTERY_MOUNT == "top"."""
    p = Plate("top_plate", PLATE_W, PLATE_L, CORNER_R)
    for x, y in standoff_positions():
        p.add(Circle(x, y, M3_CLEAR))
    keep_out = []  # (x0, y0, x1, y1) boxes the grid must avoid
    # Cable slots for sensor wires down to the board
    for sy in (-1, 1):
        x, y, w, h = 0.0, sy * 40.0, 40.0, 8.0
        p.add(RRect(x, y, w, h, h / 2))  # full half-round ends (matches the SolidCraft model)
        keep_out.append((x - w / 2 - 4, y - h / 2 - 4, x + w / 2 + 4, y + h / 2 + 4))
    if BATTERY_MOUNT == "top":
        bx, by = battery_footprint()
        keep_out.append((-bx / 2 - 10, -by / 2 - 2, bx / 2 + 10, by / 2 + 2))
        for x, y, w, h in strap_slots():
            p.add(RRect(x, y, w, h, min(w, h) / 2 - 0.01))
            keep_out.append((x - w / 2 - 4, y - h / 2 - 4, x + w / 2 + 4, y + h / 2 + 4))
    arrow_xy = (0.0, 0.0) if BATTERY_MOUNT == "under" else (-60.0, 0.0)
    keep_out.append((arrow_xy[0] - 13, arrow_xy[1] - 15, arrow_xy[0] + 13, arrow_xy[1] + 15))
    # M3 accessory grid, 10 mm pitch
    for j in range(-9, 10):
        y = j * 10.0
        if abs(y) > PLATE_L / 2 - 10.0:
            continue
        for i in range(-7, 8):
            x = i * 10.0
            if abs(x) > PLATE_W / 2 - 10.0:
                continue
            if any(math.hypot(x - sx, y - sy) < 8.0 for sx, sy in standoff_positions()):
                continue
            if any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in keep_out):
                continue
            p.add(Circle(x, y, M3_CLEAR))
    if SENSORS:
        for x, y in LD06_HOLES:  # LD06 lidar (M2.5)
            p.add(Circle(x, y, LD06_HOLE_D))
    p.add(front_arrow(*arrow_xy))
    return p


def make_coupon() -> Plate:
    """Cut this first (costs pennies): checks bracket hole pattern and M3 hole fit."""
    p = Plate("fit_test_coupon", 46.0, 56.0, 3.0)
    # One bracket pattern; bracket face edge = coupon edge at x = +23
    edge = 23.0
    for row in BRK_HOLE_ROWS:
        for dy in (-BRK_HOLE_SPACING / 2, BRK_HOLE_SPACING / 2):
            p.add(Slot(edge - row, 8.0 + dy, BRK_SLOT_EXTRA, M3_CLEAR, 0.0))
    # Hole-size ladder along the bottom: 3.0 / 3.2 / 3.4 / 3.6
    for i, d in enumerate((3.0, 3.2, 3.4, 3.6)):
        p.add(Circle(-15.0 + i * 10.0, -20.0, d))
    # 40 mm reference line to check scale with calipers
    p.add(Polyline([(-20.0, -10.0), (20.0, -10.0)], False))
    p.add(Polyline([(-20.0, -12.0), (-20.0, -8.0)], False), Polyline([(20.0, -12.0), (20.0, -8.0)], False))
    return p


# =============================================================================
# 2D geometry helpers
# =============================================================================
def slot_geometry(s: Slot):
    a = math.radians(s.angle)
    ux, uy = math.cos(a), math.sin(a)
    h = s.length / 2
    c1 = (s.x - ux * h, s.y - uy * h)
    c2 = (s.x + ux * h, s.y + uy * h)
    return c1, c2, s.width / 2, a


def rrect_corners(x, y, w, h, r):
    r = min(r, w / 2 - 1e-6, h / 2 - 1e-6)
    return [(x + w / 2 - r, y + h / 2 - r, 0), (x - w / 2 + r, y + h / 2 - r, 90),
            (x - w / 2 + r, y - h / 2 + r, 180), (x + w / 2 - r, y - h / 2 + r, 270)], r


# =============================================================================
# DXF
# =============================================================================
def write_dxf(plate: Plate, path: Path):
    import ezdxf

    doc = ezdxf.new("R2010", setup=False)
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4
    doc.layers.add(CUT, color=1)      # red
    doc.layers.add(ENGRAVE, color=5)  # blue
    msp = doc.modelspace()

    def rrect(x, y, w, h, r, layer):
        corners, r = rrect_corners(x, y, w, h, r)
        for i, (cx, cy, start) in enumerate(corners):
            msp.add_arc((cx, cy), r, start, start + 90, dxfattribs={"layer": layer})
            nx, ny, nstart = corners[(i + 1) % 4]
            a_end = math.radians(start + 90)
            b_start = math.radians(nstart)
            msp.add_line((cx + r * math.cos(a_end), cy + r * math.sin(a_end)),
                         (nx + r * math.cos(b_start), ny + r * math.sin(b_start)), dxfattribs={"layer": layer})

    rrect(0, 0, plate.w, plate.h, plate.r, CUT)
    for f in plate.features:
        if isinstance(f, Circle):
            msp.add_circle((f.x, f.y), f.d / 2, dxfattribs={"layer": f.layer})
        elif isinstance(f, RRect):
            rrect(f.x, f.y, f.w, f.h, f.r, f.layer)
        elif isinstance(f, Slot):
            c1, c2, r, a = slot_geometry(f)
            deg = math.degrees(a)
            msp.add_arc(c2, r, deg - 90, deg + 90, dxfattribs={"layer": f.layer})
            msp.add_arc(c1, r, deg + 90, deg + 270, dxfattribs={"layer": f.layer})
            nx, ny = -math.sin(a) * r, math.cos(a) * r
            msp.add_line((c1[0] + nx, c1[1] + ny), (c2[0] + nx, c2[1] + ny), dxfattribs={"layer": f.layer})
            msp.add_line((c1[0] - nx, c1[1] - ny), (c2[0] - nx, c2[1] - ny), dxfattribs={"layer": f.layer})
        elif isinstance(f, Polyline):
            msp.add_lwpolyline(f.points, close=f.closed, dxfattribs={"layer": f.layer})
    doc.saveas(path)


# =============================================================================
# SVG (mm units, hairline strokes: red = cut, blue = engrave)
# =============================================================================
def svg_paths(plate: Plate, margin: float, offset=(0.0, 0.0)):
    """(layer, path_d) in SVG page coordinates: origin top-left, Y down, all
    coordinates positive and no transforms - the simplest form for laser
    software (LightBurn, LaserGRBL, RDWorks, Inkscape) to import."""
    ox, oy = plate.w / 2 + margin + offset[0], plate.h / 2 + margin + offset[1]

    def P(x, y):  # plate coords (Y up, centred) -> page coords
        return f"{x + ox:.3f},{oy - y:.3f}"

    # Flipping Y mirrors every arc, so each sweep flag below is the mirror of
    # the counter-clockwise direction the geometry is built in.
    out = []

    def rrect_d(x, y, w, h, r):
        corners, r = rrect_corners(x, y, w, h, r)
        d = ""
        for i, (cx, cy, start) in enumerate(corners):
            a0, a1 = math.radians(start), math.radians(start + 90)
            p0 = (cx + r * math.cos(a0), cy + r * math.sin(a0))
            p1 = (cx + r * math.cos(a1), cy + r * math.sin(a1))
            d += ("M" if i == 0 else "L") + P(*p0)
            d += f"A{r:.3f},{r:.3f} 0 0 0 " + P(*p1)
        return d + "Z"

    out.append((CUT, rrect_d(0, 0, plate.w, plate.h, plate.r)))
    for f in plate.features:
        if isinstance(f, Circle):
            r = f.d / 2
            out.append((f.layer, "M" + P(f.x + r, f.y) + f"A{r:.3f},{r:.3f} 0 1 0 " + P(f.x - r, f.y)
                        + f"A{r:.3f},{r:.3f} 0 1 0 " + P(f.x + r, f.y) + "Z"))
        elif isinstance(f, RRect):
            out.append((f.layer, rrect_d(f.x, f.y, f.w, f.h, f.r)))
        elif isinstance(f, Slot):
            c1, c2, r, a = slot_geometry(f)
            nx, ny = -math.sin(a) * r, math.cos(a) * r
            out.append((f.layer, "M" + P(c1[0] + nx, c1[1] + ny) + "L" + P(c2[0] + nx, c2[1] + ny)
                        + f"A{r:.3f},{r:.3f} 0 0 1 " + P(c2[0] - nx, c2[1] - ny)
                        + "L" + P(c1[0] - nx, c1[1] - ny)
                        + f"A{r:.3f},{r:.3f} 0 0 1 " + P(c1[0] + nx, c1[1] + ny) + "Z"))
        elif isinstance(f, Polyline):
            d = "M" + "L".join(P(x, y) for x, y in f.points) + ("Z" if f.closed else "")
            out.append((f.layer, d))
    return out


def write_svg(plate: Plate, path: Path):
    margin = 2.0
    w, h = plate.w + 2 * margin, plate.h + 2 * margin
    # Pure red / pure blue match LightBurn's default layer colours exactly.
    colours = {CUT: "#ff0000", ENGRAVE: "#0000ff"}
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" viewBox="0 0 {w:.3f} {h:.3f}">',
        f"<!-- {plate.name}: {plate.w:g} x {plate.h:g} mm, {ACRYLIC_T:g} mm acrylic. red = cut, blue = engrave/score -->",
    ]
    for layer, d in svg_paths(plate, margin):
        lines.append(f'<path fill="none" stroke="{colours[layer]}" stroke-width="0.01" d="{d}"/>')
    lines.append("</svg>")
    path.write_text("\n".join(lines) + "\n")


SHEET_GAP = 6.0  # mm between parts on the combined cut sheet


def write_sheet_svg(plates, path: Path):
    """All given plates side by side on one sheet, for cutting in one job.
    Same flat, transform-free paths as the single-plate files."""
    margin = 2.0
    x = 0.0
    paths = []
    height = 0.0
    for plate in plates:
        paths += svg_paths(plate, margin, offset=(x, 0.0))
        x += plate.w + SHEET_GAP
        height = max(height, plate.h)
    w, h = x - SHEET_GAP + 2 * margin, height + 2 * margin
    colours = {CUT: "#ff0000", ENGRAVE: "#0000ff"}
    names = " + ".join(p.name for p in plates)
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" viewBox="0 0 {w:.3f} {h:.3f}">',
        f"<!-- cut sheet: {names}; needs {w:.0f} x {h:.0f} mm of {ACRYLIC_T:g} mm acrylic. red = cut, blue = engrave/score -->",
    ]
    for layer, d in paths:
        lines.append(f'<path fill="none" stroke="{colours[layer]}" stroke-width="0.01" d="{d}"/>')
    lines.append("</svg>")
    path.write_text("\n".join(lines) + "\n")
    return w, h


# =============================================================================
# LightBurn project (.lbrn2)
# =============================================================================
# Layer numbers follow LightBurn's palette: 01 = blue, 02 = red - the same
# colours as the SVG/DXF files. Power and speed are STARTING POINTS for a 40-60 W
# CO2 laser and 1/4" cast acrylic: run a material test and adjust them on the
# laser before cutting the plates.
LBRN_LAYERS = {
    ENGRAVE: dict(index=1, name="SCORE arrows - low power, set for your laser", kind="Cut",
                  min_power=12, max_power=15, speed=150, passes=1, priority=0),
    CUT: dict(index=2, name="CUT 1-4in acrylic - verify power and speed", kind="Cut",
              min_power=85, max_power=90, speed=6, passes=1, priority=1),
}


def _lbrn_shapes(plate: Plate, ox: float, oy: float):
    """XML for one plate, centred at (ox, oy) in LightBurn's Y-up mm coordinates."""
    out = []

    def xform(x, y, angle=0.0):
        a = math.radians(angle)
        c, s = round(math.cos(a), 9) + 0.0, round(math.sin(a), 9) + 0.0   # + 0.0 turns -0.0 into 0
        return f"<XForm>{c:g} {s:g} {-s + 0.0:g} {c:g} {ox + x:.4f} {oy + y:.4f}</XForm>"

    def rect(x, y, w, h, r, layer, angle=0.0):
        r = min(r, w / 2, h / 2)
        out.append(f'    <Shape Type="Rect" CutIndex="{LBRN_LAYERS[layer]["index"]}" W="{w:.4f}" H="{h:.4f}" Cr="{r:.4f}">\n'
                   f'        {xform(x, y, angle)}\n    </Shape>')

    rect(0, 0, plate.w, plate.h, plate.r, CUT)
    for f in plate.features:
        if isinstance(f, Circle):
            out.append(f'    <Shape Type="Ellipse" CutIndex="{LBRN_LAYERS[f.layer]["index"]}" Rx="{f.d / 2:.4f}" Ry="{f.d / 2:.4f}">\n'
                       f'        {xform(f.x, f.y)}\n    </Shape>')
        elif isinstance(f, RRect):
            rect(f.x, f.y, f.w, f.h, f.r, f.layer)
        elif isinstance(f, Slot):  # stadium = rounded rect with full-radius ends
            rect(f.x, f.y, f.length + f.width, f.width, f.width / 2, f.layer, f.angle)
        elif isinstance(f, Polyline):
            verts = "".join(f"V{ox + x:.4f} {oy + y:.4f}c0x1c1x1" for x, y in f.points)
            n = len(f.points)
            prims = "".join(f"L{i} {i + 1}" for i in range(n - 1)) + (f"L{n - 1} 0" if f.closed else "")
            out.append(f'    <Shape Type="Path" CutIndex="{LBRN_LAYERS[f.layer]["index"]}">\n'
                       f'        <XForm>1 0 0 1 0 0</XForm>\n'
                       f'        <VertList>{verts}</VertList>\n        <PrimList>{prims}</PrimList>\n    </Shape>')
    return out


def write_lbrn2(plates, path: Path, gap: float = SHEET_GAP, margin: float = 2.0):
    """Plates side by side (same layout as the SVG cut sheet) as a LightBurn project."""
    used = {CUT} | {f.layer for p in plates for f in p.features}
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<LightBurnProject AppVersion="1.4.00" FormatVersion="1" MaterialHeight="{ACRYLIC_T:g}" '
             f'MirrorX="False" MirrorY="False">',
             '    <Notes ShowOnLoad="1" Notes="ESP32 4WD robot chassis, generated by hardware/chassis/chassis.py. '
             f'Material: {ACRYLIC_T:g} mm cast acrylic. Layer 02 (red) = cut, layer 01 (blue) = score. '
             'The power and speed values are starting points only - run a material test first, cut the fit '
             'coupon, and keep Optimization > Cut inner shapes first enabled."/>']
    for layer in (ENGRAVE, CUT):
        if layer not in used:
            continue
        L = LBRN_LAYERS[layer]
        lines += [f'    <CutSetting type="{L["kind"]}">',
                  f'        <index Value="{L["index"]}"/>', f'        <name Value="{L["name"]}"/>',
                  f'        <minPower Value="{L["min_power"]}"/>', f'        <maxPower Value="{L["max_power"]}"/>',
                  f'        <speed Value="{L["speed"]}"/>', f'        <numPasses Value="{L["passes"]}"/>',
                  f'        <priority Value="{L["priority"]}"/>', '    </CutSetting>']
    height = max(p.h for p in plates)
    x = margin
    for p in plates:
        lines += _lbrn_shapes(p, x + p.w / 2, margin + height / 2)
        x += p.w + gap
    lines.append("</LightBurnProject>")
    path.write_text("\n".join(lines) + "\n")


# =============================================================================
# 1:1 PDF print template (Letter and A4 both fit)
# =============================================================================
def write_pdf(plates, path: Path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.path import Path as MPath
    from matplotlib.patches import PathPatch

    page_w, page_h = 210.0, 279.4  # fits both A4 (210x297) and Letter (215.9x279.4)
    inch = 25.4


    with PdfPages(path) as pdf:
        for plate in plates:
            fig = plt.figure(figsize=(page_w / inch, page_h / inch))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_xlim(-page_w / 2, page_w / 2)
            ax.set_ylim(-page_h / 2, page_h / 2)
            ax.set_aspect("equal")
            ax.axis("off")
            for layer, pts_list in tessellate(plate):
                for pts in pts_list:
                    xs, ys = zip(*pts)
                    ax.plot(xs, ys, color="red" if layer == CUT else "blue", linewidth=0.4)
            # Scale check bar: 100 mm
            y0 = -page_h / 2 + 12
            ax.plot([-50, 50], [y0, y0], color="black", linewidth=0.8)
            for x in (-50, 50):
                ax.plot([x, x], [y0 - 2, y0 + 2], color="black", linewidth=0.8)
            ax.text(0, y0 + 3, "this bar must measure exactly 100 mm", ha="center", fontsize=7)
            ax.text(0, page_h / 2 - 8, f"{plate.name} - 1:1 template - print at 100 % / 'actual size', no 'fit to page'",
                    ha="center", fontsize=8)
            pdf.savefig(fig)
            plt.close(fig)


def tessellate(plate: Plate, seg=48):
    """Polylines for each feature (for PDF and the preview)."""
    def arc(cx, cy, r, a0, a1, n):
        return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]

    def rrect_pts(x, y, w, h, r):
        corners, r = rrect_corners(x, y, w, h, r)
        pts = []
        for cx, cy, start in corners:
            pts += arc(cx, cy, r, math.radians(start), math.radians(start + 90), 8)
        return pts + [pts[0]]

    out = {CUT: [], ENGRAVE: []}
    out[CUT].append(rrect_pts(0, 0, plate.w, plate.h, plate.r))
    for f in plate.features:
        if isinstance(f, Circle):
            out[f.layer].append(arc(f.x, f.y, f.d / 2, 0, 2 * math.pi, seg))
        elif isinstance(f, RRect):
            out[f.layer].append(rrect_pts(f.x, f.y, f.w, f.h, f.r))
        elif isinstance(f, Slot):
            c1, c2, r, a = slot_geometry(f)
            pts = arc(c2[0], c2[1], r, a - math.pi / 2, a + math.pi / 2, 12) + arc(c1[0], c1[1], r, a + math.pi / 2, a + 3 * math.pi / 2, 12)
            out[f.layer].append(pts + [pts[0]])
        elif isinstance(f, Polyline):
            pts = list(f.points) + ([f.points[0]] if f.closed else [])
            out[f.layer].append(pts)
    return list(out.items())


# =============================================================================
# 3D model + checks
# =============================================================================
def plate_solid(plate: Plate, z0: float):
    import cadquery as cq

    # Exactly the cut-file geometry (rounded slot corners included), so the 3D
    # model, the STEP export and the collision checks match what gets cut.
    sk = cq.Sketch().rect(plate.w, plate.h).vertices().fillet(plate.r)
    rrects = []
    for f in plate.features:
        if f.layer != CUT:
            continue
        if isinstance(f, Circle):
            sk = sk.push([(f.x, f.y)]).circle(f.d / 2, mode="s").reset()
        elif isinstance(f, RRect):
            rrects.append(f)
        elif isinstance(f, Slot):
            sk = sk.push([(f.x, f.y)]).slot(f.length, f.width, angle=f.angle, mode="s").reset()
    solid = cq.Workplane("XY").workplane(offset=z0).placeSketch(sk).extrude(ACRYLIC_T)
    for f in rrects:
        r = min(f.r, f.w / 2 - 1e-3, f.h / 2 - 1e-3)
        cutter = (cq.Workplane("XY").workplane(offset=z0 - 1)
                  .sketch().rect(f.w, f.h).vertices().fillet(r).finalize()
                  .extrude(ACRYLIC_T + 2).translate((f.x, f.y, 0)))
        solid = solid.cut(cutter)
    return solid


def sensor_parts():
    """Simplified sensor bodies (name, workplane, rgba), from the SolidCraft model.
    Used by the collision checks here and drawn by full_model.py."""
    import cadquery as cq

    if not SENSORS:
        return []
    top = 2 * ACRYLIC_T + STANDOFF_H

    def bx(l, w, h, cx, cy, cz):
        return cq.Workplane("XY").box(l, w, h).translate((cx, cy, cz))

    def cz(d, h, x, y, z0):
        return cq.Workplane("XY").workplane(offset=z0).center(x, y).circle(d / 2).extrude(h)

    out = []
    lidar = bx(LD06_BASE, LD06_BASE, LD06_BASE_H, 0, 0, top + LD06_BASE_H / 2).union(
        cz(LD06_HEAD_D, LD06_HEAD_H, 0, 0, top + LD06_BASE_H))
    out.append(("sensor_ld06", lidar, (0.12, 0.12, 0.13, 1.0)))
    yb = PLATE_L / 2
    bracket = bx(50, 12, 3, 0, yb - 9.5, -1.5).union(bx(50, 3, 25, 0, yb - 5, -15.5))
    out.append(("sensor_front_tof_bracket", bracket, (0.95, 0.55, 0.1, 1.0)))
    out.append(("sensor_front_tof_board", bx(18, 1.6, 13, 0, yb - 2.7, -16), (0.1, 0.3, 0.7, 1.0)))
    for tag, sx in (("left", -1), ("right", 1)):
        cx = sx * CLIFF_X
        legs = None
        for dx in (-CLIFF_HOLE_SPACING / 2, CLIFF_HOLE_SPACING / 2):
            leg = cz(5.0, CLIFF_STANDOFF_H, cx + dx, CLIFF_Y, -CLIFF_STANDOFF_H)
            legs = leg if legs is None else legs.union(leg)
        out.append((f"sensor_cliff_{tag}_standoffs", legs, (0.93, 0.92, 0.88, 1.0)))
        out.append((f"sensor_cliff_{tag}_board", bx(25, 10.7, 1.6, cx, CLIFF_Y, -CLIFF_STANDOFF_H - 0.8),
                    (0.1, 0.3, 0.7, 1.0)))
    ix, iy = IMU_XY
    out.append(("sensor_imu_carrier", bx(30, 30, 3, ix, iy, top + 1.5), (0.95, 0.55, 0.1, 1.0)))
    out.append(("sensor_imu_board", bx(25.6, 22.7, 1.6, ix, iy, top + 6.8).union(cz(4.5, 3, ix, iy, top + 3)),
                (0.1, 0.3, 0.7, 1.0)))
    ina_x = sum(x for x, _ in INA_HOLES) / 2
    ina_y = INA_HOLES[0][1]
    out.append(("sensor_ina_carrier", bx(30, 24, 2, ina_x, ina_y, ACRYLIC_T + 1), (0.95, 0.55, 0.1, 1.0)))
    out.append(("sensor_ina_board", bx(27, 20, 1.6, ina_x, ina_y, ACRYLIC_T + 2.8), (0.1, 0.3, 0.7, 1.0)))
    return out


def build_assembly(bottom: Plate, top: Plate):
    import cadquery as cq

    parts = {}  # name -> (workplane, colour)
    axis_z = -BRK_AXIS_FROM_FLANGE
    half_w = PLATE_W / 2

    parts["bottom_plate"] = (plate_solid(bottom, 0.0), (0.75, 0.88, 1.0, 0.55))
    top_z = ACRYLIC_T + STANDOFF_H
    parts["top_plate"] = (plate_solid(top, top_z), (0.75, 0.88, 1.0, 0.55))

    def cyl_x(d, x0, x1, y, z):
        return cq.Workplane("YZ").workplane(offset=min(x0, x1)).center(y, z).circle(d / 2).extrude(abs(x1 - x0))

    for i, (side, y) in enumerate(motor_positions()):
        tag = f"{'L' if side < 0 else 'R'}{'F' if y > 0 else 'B'}"
        s = side
        face_out = s * half_w
        face_in = s * (half_w - BRK_T)
        # bracket: flange under the plate + vertical face
        flange = cq.Workplane("XY").box(BRK_FLANGE_DEPTH, BRK_FACE_W, BRK_T).translate(
            (s * (half_w - BRK_FLANGE_DEPTH / 2), y, -BRK_T / 2))
        face = cq.Workplane("XY").box(BRK_T, BRK_FACE_W, BRK_FACE_H - BRK_T).translate(
            (s * (half_w - BRK_T / 2), y, -BRK_T - (BRK_FACE_H - BRK_T) / 2))
        face = face.cut(cyl_x(8.0, face_out - s * 5, face_out + s * 5, y, axis_z))
        parts[f"bracket_{tag}"] = (flange.union(face), (0.15, 0.15, 0.15, 1.0))
        # flange screws: nut + screw tail under the flange (M3 x BRK_SCREW_L from above)
        hw = None
        for row in BRK_HOLE_ROWS:
            for dy in (-BRK_HOLE_SPACING / 2, BRK_HOLE_SPACING / 2):
                x = s * (half_w - row)
                nut = cq.Workplane("XY").center(x, y + dy).polygon(6, 6.35).extrude(-2.4).translate((0, 0, -BRK_T))
                tail = cq.Workplane("XY").center(x, y + dy).circle(1.5).extrude(-(BRK_SCREW_L - ACRYLIC_T - BRK_T)).translate((0, 0, -BRK_T))
                piece = nut.union(tail)
                hw = piece if hw is None else hw.union(piece)
        parts[f"bracket_screws_{tag}"] = (hw, (0.6, 0.6, 0.6, 1.0))
        # motor (inward from the face)
        x0 = face_in
        x1 = x0 - s * GEARBOX_L
        x2 = x1 - s * MOTOR_L
        x3 = x2 - s * ENCODER_L
        motor = cyl_x(GEARBOX_D, x0, x1, y, axis_z).union(cyl_x(MOTOR_D, x1, x2, y, axis_z)).union(cyl_x(MOTOR_D, x2, x3, y, axis_z))
        # 6-pin header on the encoder PCB pointing up, plus the mating plug and
        # wire bend above it (rotate the motor in its bracket so it points up).
        conn_h = CONNECTOR[2] + PLUG_H
        conn_z0 = axis_z + MOTOR_D / 2 - 4.0
        conn = cq.Workplane("XY").box(CONNECTOR[0], CONNECTOR[1], conn_h).translate(
            (x3 + s * (CONNECTOR[0] / 2 + 0.5), y, conn_z0 + conn_h / 2))
        parts[f"motor_{tag}"] = (motor.union(conn), (0.8, 0.8, 0.82, 1.0))
        # wheel
        w0 = face_out + s * WHEEL_GAP
        w1 = w0 + s * WHEEL_W
        parts[f"wheel_{tag}"] = (cyl_x(WHEEL_D, w0, w1, y, axis_z), (0.2, 0.2, 0.22, 1.0))

    # what holds the decks apart
    if DECK_SUPPORT == "panels":
        for side, tag in ((-1, "left"), (1, "right")):
            parts[f"side_panel_{tag}"] = (side_panel_solid(side), PANEL_COLOUR)
    else:
        for i, (x, y) in enumerate(standoff_positions()):
            so = cq.Workplane("XY").center(x, y).polygon(6, 6.35).extrude(STANDOFF_H).translate((0, 0, ACRYLIC_T))
            parts[f"standoff_{i}"] = (so, (0.85, 0.7, 0.3, 1.0))

    # battery + straps
    bx, by = battery_footprint()
    bz = BATTERY[2]
    if BATTERY_MOUNT == "under":
        z_batt = -bz / 2 - 0.2                     # hangs under the lower deck
        strap_z_top, strap_z_bot = ACRYLIC_T, -bz - 0.2
    else:
        z_batt = top_z + ACRYLIC_T + bz / 2        # sits on the top deck
        strap_z_top, strap_z_bot = top_z + ACRYLIC_T + bz, top_z
    parts["battery"] = (cq.Workplane("XY").box(bx, by, bz).translate((0, 0, z_batt)), (0.2, 0.35, 0.8, 1.0))
    # Each strap: a band over the top and one underneath (the vertical runs
    # pass through the slots, which the plate model already cuts out).
    for i, k in enumerate((-1, 1)):
        for j, zc in enumerate((strap_z_top + 0.75, strap_z_bot - 0.75)):
            if BATTERY_MOUNT == "under":
                band = cq.Workplane("XY").box(STRAP_W, by + 2 * (3.0 + STRAP_SLOT_W), 1.5).translate((k * STRAP_OFFSET, 0, zc))
            else:
                band = cq.Workplane("XY").box(bx + 2 * (3.0 + STRAP_SLOT_W), STRAP_W, 1.5).translate((0, k * STRAP_OFFSET, zc))
            parts[f"strap_{i}_{j}"] = (band, (0.1, 0.1, 0.1, 1.0))

    # controller board on nylon standoffs on the LOWER deck
    board_z = ACRYLIC_T + BOARD_STANDOFF_H
    board = cq.Workplane("XY").box(BOARD_L, BOARD_W, BOARD_T).translate((0, 0, board_z + BOARD_T / 2))
    comps = cq.Workplane("XY").box(BOARD_L - 4, BOARD_W - 4, BOARD_COMPONENT_H).translate(
        (0, 0, board_z + BOARD_T + BOARD_COMPONENT_H / 2))
    parts["maker_esp32"] = (board, (0.1, 0.45, 0.3, 1.0))
    parts["board_components"] = (comps, (0.25, 0.25, 0.3, 0.6))
    for i, (x, y) in enumerate(board_hole_positions()):
        so = cq.Workplane("XY").center(x, y).polygon(6, 5.5).extrude(BOARD_STANDOFF_H).translate((0, 0, ACRYLIC_T))
        parts[f"board_standoff_{i}"] = (so, (0.95, 0.95, 0.9, 1.0))
    for name, wp, rgba in sensor_parts():
        parts[name] = (wp, rgba)
    return parts


def run_checks(parts, bottom: Plate, top: Plate):
    problems = []
    names = list(parts)
    solids = {n: parts[n][0].val() for n in names}
    # 1. no two parts may overlap
    for i, a in enumerate(names):
        bba = solids[a].BoundingBox()
        for b in names[i + 1:]:
            bbb = solids[b].BoundingBox()
            if (bba.xmax < bbb.xmin or bbb.xmax < bba.xmin or bba.ymax < bbb.ymin or bbb.ymax < bba.ymin
                    or bba.zmax < bbb.zmin or bbb.zmax < bba.zmin):
                continue
            vol = solids[a].intersect(solids[b]).Volume()
            if vol > 0.01:
                problems.append(f"COLLISION {a} <-> {b}: {vol:.1f} mm^3")
    # 2. ground clearance (everything except wheels)
    ground = -BRK_AXIS_FROM_FLANGE - WHEEL_D / 2
    lowest = min((solids[n].BoundingBox().zmin, n) for n in names if not n.startswith("wheel"))
    clearance = lowest[0] - ground
    if clearance < GROUND_CLEARANCE_MIN:
        problems.append(f"ground clearance {clearance:.1f} mm at {lowest[1]} (< {GROUND_CLEARANCE_MIN})")
    # 3. every feature inside its plate with >= 2 mm of material to the edge
    for plate in (bottom, top):
        for layer, polys in tessellate(plate):
            if layer != CUT:
                continue
            for poly in polys[1:]:
                for x, y in poly:
                    if abs(x) > plate.w / 2 - 2.0 or abs(y) > plate.h / 2 - 2.0:
                        problems.append(f"{plate.name}: feature at ({x:.1f},{y:.1f}) too close to the edge")
                        break
    # 4b. engravings must not run over cut-outs (they'd be cut away)
    for plate in (bottom, top, make_coupon()):
        cut_boxes = []
        for layer, polys in tessellate(plate):
            if layer == CUT:
                for poly in polys[1:]:
                    xs, ys = zip(*poly)
                    cut_boxes.append((min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1))
        for f in plate.features:
            if isinstance(f, Polyline) and f.layer == ENGRAVE:
                pts = list(f.points) + ([f.points[0]] if f.closed else [])
                samples = [(a[0] + (b[0] - a[0]) * t / 10, a[1] + (b[1] - a[1]) * t / 10)
                           for a, b in zip(pts, pts[1:]) for t in range(11)]
                if any(x0 <= x <= x1 and y0 <= y <= y1 for x, y in samples for x0, y0, x1, y1 in cut_boxes):
                    problems.append(f"{plate.name}: engraving near ({pts[0][0]:.0f},{pts[0][1]:.0f}) overlaps a cut-out")
    # 4. minimum web between holes (acrylic cracks below ~2 mm)
    for plate in (bottom, top):
        circles = [f for f in plate.features if isinstance(f, Circle) and f.layer == CUT]
        for i, a in enumerate(circles):
            for b in circles[i + 1:]:
                web = math.hypot(a.x - b.x, a.y - b.y) - (a.d + b.d) / 2
                if web < 2.0:
                    problems.append(f"{plate.name}: holes at ({a.x},{a.y}) and ({b.x},{b.y}) only {web:.1f} mm apart")
    # 5. room behind the motors for their power tabs and wires
    end_gap = 2 * motor_inner_end_x()
    if end_gap < MOTOR_END_GAP_MIN:
        problems.append(f"only {end_gap:.1f} mm between opposing motor ends (< {MOTOR_END_GAP_MIN})")
    # 5b. front and rear tyres must not touch
    if WHEELBASE - WHEEL_D < WHEEL_TO_WHEEL_MIN:
        problems.append(f"front/rear tyres only {WHEELBASE - WHEEL_D:.1f} mm apart")
    # 5c. the board must not sit over the wire slots or the power slot (wires
    # come up beside it, and it needs to be reachable)
    x_in, x_out = wire_slot_x_range()
    slot_y0 = WHEELBASE / 2 - (CONNECTOR[1] + 6.0) / 2
    if BOARD_W / 2 + 2.0 > slot_y0:
        problems.append("board overlaps the wire slots (shorter board side vs wheelbase)")
    if BATTERY_MOUNT not in ("under", "top"):
        problems.append(f"BATTERY_MOUNT must be 'under' or 'top', not {BATTERY_MOUNT!r}")
    # 5d. physics: spin-in-place torque and tip-over margin
    phys = physics(parts)
    if phys["turn_frac_stall"] > TURN_TORQUE_MAX_FRACTION:
        problems.append(f"turning in place needs {phys['turn_kgcm']:.2f} kg.cm per wheel = "
                        f"{phys['turn_frac_stall'] * 100:.0f}% of stall (> {TURN_TORQUE_MAX_FRACTION * 100:.0f}%)")
    if phys["tip_margin"] < TIP_MARGIN_MIN:
        problems.append(f"tip-over margin {phys['tip_margin']:.2f} (< {TIP_MARGIN_MIN}): it could tip under hard braking")
    # 5e. side panels: the USB cable must reach the board through a window, and
    # every insert needs plastic all round it
    if DECK_SUPPORT == "panels":
        import cadquery as cq

        usb_side = -DC_JACK_SIDE
        usb_z = ACRYLIC_T + BOARD_STANDOFF_H + BOARD_T + BOARD_USB_Z
        x0 = BOARD_L / 2 - 1.0
        plug = (cq.Workplane("XY").box(PLATE_W / 2 + 10 - x0, USB_PLUG[0], USB_PLUG[1])
                .translate(((PLATE_W / 2 + 10 + x0) / 2, BOARD_USB_Y, usb_z)))
        if usb_side < 0:
            plug = plug.mirror("YZ")
        panel = solids[f"side_panel_{'right' if usb_side > 0 else 'left'}"]
        if panel.intersect(plug.val()).Volume() > 0.01:
            problems.append("side panel blocks the board's USB plug - move or enlarge a window")
        for side in (-1, 1):
            for x, y in panel_deck_inserts(side) + panel_bracket_inserts(side):
                wall = PANEL_BOSS_D / 2 - INSERT_HOLE_D / 2
                if wall < 2.2:
                    problems.append(f"only {wall:.1f} mm of plastic round the insert at ({x},{y})")
        if not panel_windows(1):
            problems.append("side panel has no window for cables")
    elif DECK_SUPPORT != "standoffs":
        problems.append(f"DECK_SUPPORT must be 'panels' or 'standoffs', not {DECK_SUPPORT!r}")
    # 6. a strap must not be wider than the battery is long (it would slip off)
    if 2 * STRAP_OFFSET + STRAP_W > BATTERY[0] + 2.0:
        problems.append("straps overhang the battery ends - reduce STRAP_OFFSET")
    return problems, clearance


def mass_properties(parts):
    """Total mass (g) and centre of gravity (mm) from the 3D parts."""
    total = 0.0
    moment = [0.0, 0.0, 0.0]

    def add(m, c):
        nonlocal total
        total += m
        for k in range(3):
            moment[k] += m * c[k]

    for name, (wp, _) in parts.items():
        solid = wp.val()
        if name.endswith("_plate"):
            m = solid.Volume() * ACRYLIC_DENSITY
        elif name.startswith("side_panel"):
            side = 1 if name.endswith("right") else -1
            inserts = 2 * len(panel_deck_inserts(side)) + len(panel_bracket_inserts(side))
            m = solid.Volume() * PANEL_DENSITY * PANEL_FILL + inserts * INSERT_G
        else:
            key = next((k for k in sorted(MASSES_G, key=len, reverse=True) if name.startswith(k)), None)
            if key is None:
                raise KeyError(f"no mass for part {name}")
            m = MASSES_G[key]
        c = solid.Center()
        add(m, (c.x, c.y, c.z))
    add(WIRING_G, (0.0, 0.0, ACRYLIC_T + 10.0))  # wiring now lives on the lower deck
    return total, tuple(v / total for v in moment)


def physics(parts, wheelbase=None, mass_cog=None, track=None):
    """Spin-in-place torque and tip-over margin.

    Spin in place (skid steer): the tyres must scrub sideways. With friction mu
    the lateral forces at the axles (+/- L/2) resist with a moment
    mu*m*g*L/2; the left/right drive forces (+/- B/2) must overcome it, so each
    wheel needs a traction force  F = mu*m*g*L / (4*B)  and torque F*r.
    (Traction itself is only sufficient while L/B < 1.)

    Tip over: braking at deceleration a tips the robot about the front axle
    when a > g*(L/2 - y_cog)/h. If that exceeds mu*g, the tyres slide first and
    it cannot tip on a flat floor (margin > 1).
    """
    L = WHEELBASE if wheelbase is None else wheelbase
    B = track_width() if track is None else track
    mass_g, cog = mass_properties(parts) if mass_cog is None else mass_cog
    g = 9.81
    m = mass_g / 1000.0
    ground_z = -BRK_AXIS_FROM_FLANGE - WHEEL_D / 2
    h = (cog[2] - ground_z) / 1000.0
    r = WHEEL_D / 2000.0
    force = TYRE_MU * m * g * L / (4 * B)
    torque_kgcm = force * r / 9.81 * 100.0
    a_tip = g * min(L / 2 - cog[1], L / 2 + cog[1]) / 1000.0 / h
    # sideways roll-over in a turn: same idea about the outer wheels
    a_roll = g * min(B / 2 - cog[0], B / 2 + cog[0]) / 1000.0 / h
    # static load on each wheel (lever rule from the CoG position)
    fx = 0.5 + cog[0] / B
    fy = 0.5 + cog[1] / L
    loads = {"front-left": (1 - fx) * fy, "front-right": fx * fy,
             "rear-left": (1 - fx) * (1 - fy), "rear-right": fx * (1 - fy)}
    return {
        "roll_margin": a_roll / (TYRE_MU * g), "wheel_load_share": loads,
        "mass_g": mass_g, "cog": cog, "cog_h_mm": h * 1000.0, "L_over_B": L / B,
        "turn_kgcm": torque_kgcm, "turn_frac_stall": torque_kgcm / MOTOR_STALL_KGCM,
        "tip_margin": a_tip / (TYRE_MU * g), "a_tip": a_tip,
    }


def write_step(parts, path: Path):
    import cadquery as cq

    assy = cq.Assembly(name="esp32_robot_chassis")
    for name, (wp, rgba) in parts.items():
        assy.add(wp, name=name, color=cq.Color(*rgba))
    assy.export(str(path))


def write_glb(parts, path: Path):
    """glTF binary for the web viewer (viewer.html) and renders."""
    import cadquery as cq

    assy = cq.Assembly(name="esp32_robot_chassis")
    for name, (wp, rgba) in parts.items():
        assy.add(wp, name=name, color=cq.Color(*rgba))
    assy.export(str(path), tolerance=0.05, angularTolerance=0.2)


def sweep_track(parts):
    """Track-width trade-off: wider = easier turning but a wider robot."""
    mc = mass_properties(parts)
    min_w = 2 * (PLATE_W / 2 - motor_inner_end_x()) + MOTOR_END_GAP_MIN
    print(f"\nTrack sweep at wheelbase {WHEELBASE:g} mm (plate width sets the track; motors need >= {min_w:.0f} mm)")
    print("  plate W   track B   overall W   spin torque/wheel   % stall   roll margin")
    for w in (130, 140, 150, 160, 170, 180, 200):
        if w < min_w:
            continue
        b = w + 2 * (WHEEL_GAP + WHEEL_W / 2)
        p = physics(parts, mass_cog=mc, track=b)
        print(f"  {w:5d}     {b:5.0f}      {b + WHEEL_W:5.0f}       {p['turn_kgcm']:.2f} kg.cm         {p['turn_frac_stall'] * 100:5.0f}%"
              f"      {p['roll_margin']:.2f}{'   <- current' if w == PLATE_W else ''}")


def sweep(parts):
    """Wheelbase trade-off table (mass and CoG from the current design)."""
    mc = mass_properties(parts)
    print(f"\nWheelbase sweep  (mass {mc[0]:.0f} g, CoG height {physics(parts, mass_cog=mc)['cog_h_mm']:.0f} mm, "
          f"track {track_width():g} mm, mu {TYRE_MU})")
    print("  L mm   L/B   spin torque/wheel   % stall   tip margin   verdict")
    for L in range(70, 151, 10):
        p = physics(parts, wheelbase=L, mass_cog=mc)
        issues = []
        if L - WHEEL_D < WHEEL_TO_WHEEL_MIN:
            issues.append("tyres touch")
        if p["tip_margin"] < TIP_MARGIN_MIN:
            issues.append("can tip")
        if p["turn_frac_stall"] > TURN_TORQUE_MAX_FRACTION:
            issues.append("weak turning")
        print(f"  {L:4d}  {p['L_over_B']:.2f}   {p['turn_kgcm']:.2f} kg.cm         {p['turn_frac_stall'] * 100:5.0f}%"
              f"      {p['tip_margin']:.2f}       {', '.join(issues) or 'ok'}{'   <- current' if L == WHEELBASE else ''}")


def main():
    out = Path(__file__).resolve().parent / "out"
    out.mkdir(exist_ok=True)
    bottom, top, coupon = make_bottom_plate(), make_top_plate(), make_coupon()

    parts = build_assembly(bottom, top)
    if "--sweep" in sys.argv:
        sweep(parts)
        sweep_track(parts)
        return
    problems, clearance = run_checks(parts, bottom, top)
    track = track_width()
    phys = physics(parts)
    print(f"plates {PLATE_W:g} x {PLATE_L:g} mm, wheelbase {WHEELBASE:g} mm, track (wheel centres) {track:g} mm")
    print(f"deck support: {DECK_SUPPORT}")
    print(f"ground clearance {clearance:.1f} mm, deck gap {STANDOFF_H:g} mm, "
          f"overall {track + WHEEL_W:g} W x {max(PLATE_L, WHEELBASE + WHEEL_D):g} L mm")
    print(f"mass ~{phys['mass_g']:.0f} g, CoG {phys['cog_h_mm']:.0f} mm above ground ({phys['cog'][1]:+.1f} mm fore/aft), "
          f"L/B {phys['L_over_B']:.2f}")
    print(f"spin in place: {phys['turn_kgcm']:.2f} kg.cm per wheel ({phys['turn_frac_stall'] * 100:.0f}% of stall), "
          f"tip-over margin {phys['tip_margin']:.2f}, roll-over margin {phys['roll_margin']:.2f}")
    print("wheel load share: " + ", ".join(f"{k} {v * 100:.1f}%" for k, v in phys["wheel_load_share"].items()))
    if problems:
        print("\nDESIGN CHECK FAILED:")
        for p in problems:
            print("  -", p)
        sys.exit(1)
    print("design checks: no collisions, clearances OK")

    for plate in (bottom, top, coupon):
        write_dxf(plate, out / f"{plate.name}.dxf")
        write_svg(plate, out / f"{plate.name}.svg")
    sheet_w, sheet_h = write_sheet_svg([bottom, top], out / "cut_sheet_both_plates.svg")
    write_lbrn2([bottom, top], out / "chassis_plates.lbrn2")
    write_lbrn2([coupon], out / "fit_test_coupon.lbrn2")
    print(f"cut sheet: both plates in {sheet_w:.0f} x {sheet_h:.0f} mm")
    write_pdf([bottom, top, coupon], out / "print_template_1to1.pdf")
    write_step(parts, out / "chassis_assembly.step")
    if DECK_SUPPORT == "panels":
        import cadquery as cq

        panel = side_panel_for_printing()
        cq.exporters.export(panel, str(out / "side_panel.stl"), tolerance=0.02, angularTolerance=0.1)
        cq.exporters.export(panel, str(out / "side_panel.step"))
        cq.exporters.export(insert_test_piece(), str(out / "insert_test.stl"), tolerance=0.02, angularTolerance=0.1)
        bb = panel.val().BoundingBox()
        vol = panel.val().Volume()
        print(f"side panel: {bb.xlen:.0f} x {bb.ylen:.0f} x {bb.zlen:.1f} mm on the bed, "
              f"~{vol * PANEL_DENSITY * PANEL_FILL:.0f} g PETG each; "
              f"{2 * len(panel_deck_inserts(1)) + len(panel_bracket_inserts(1))} inserts each; "
              f"windows at y {', '.join(f'{a:.0f}..{b:.0f}' for a, b in panel_windows(1))}")
    write_glb(parts, out / "chassis_assembly.glb")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
