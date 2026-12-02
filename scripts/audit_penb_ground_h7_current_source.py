"""Independent Decimal oracle for ISO 13370 H.7 coefficients, not an annual solver.

Authored from the supplied current Czech source, printed pp. 24-25, 45, 47-48.
The oracle deliberately uses a different algebraic form from the production
implementation. It does not import production code or choose an hourly ground
port, virtual resistance, reference convention, or vendor-derived correction.
"""
from decimal import Decimal, localcontext


PI = Decimal("3.141592653589793238462643383279502884197169399375105820974944592307816406286")
TABLE_DEPTHS = {"clay_silt": "2.2", "sand_gravel": "3.2", "homogeneous_rock": "4.2"}
BASE = {
    "area_m2": "100", "exposed_perimeter_m": "40", "basement_depth_m": "2",
    "wall_thickness_m": "0.4", "floor_resistance_m2k_w": "4",
    "wall_resistance_m2k_w": "1", "ground_conductivity_w_mk": "2",
    "ground_volumetric_capacity_j_m3k": "2000000",
    "interior_surface_resistance_m2k_w": "0.17",
    "exterior_surface_resistance_m2k_w": "0.04",
    "wall_interior_surface_resistance_m2k_w": "0.13",
    "wall_exterior_surface_resistance_m2k_w": "0.04",
    "periodic_penetration_method": "H.1_equation",
}

# These inputs are synthetic numerical discriminators, not a published test
# building and not fitted to any external program's annual energy result.
CASE_OVERRIDES = [
    ("floor_more_insulated", {}),
    ("wall_more_insulated", {"floor_resistance_m2k_w": "0.1", "wall_resistance_m2k_w": "10"}),
    ("zero_depth_uninsulated", {"basement_depth_m": "0", "floor_resistance_m2k_w": "0", "wall_resistance_m2k_w": "0"}),
    ("shallow_basement", {"basement_depth_m": "0.000000001"}),
    ("deep_basement", {"basement_depth_m": "30"}),
    ("small_positive_coefficients", {"area_m2": "0.01", "exposed_perimeter_m": "0.01", "basement_depth_m": "0.001", "floor_resistance_m2k_w": "100", "wall_resistance_m2k_w": "100"}),
    ("different_surface_resistances", {"interior_surface_resistance_m2k_w": "0.5", "exterior_surface_resistance_m2k_w": "0", "wall_interior_surface_resistance_m2k_w": "0.05", "wall_exterior_surface_resistance_m2k_w": "0.2"}),
    ("table_clay", {"periodic_penetration_method": "H.1_table", "periodic_soil_category": "clay_silt"}),
    ("table_sand", {"periodic_penetration_method": "H.1_table", "periodic_soil_category": "sand_gravel"}),
    ("table_rock", {"periodic_penetration_method": "H.1_table", "periodic_soil_category": "homogeneous_rock"}),
    ("equal_equivalent_and_penetration_depth", {
        "area_m2": "80", "exposed_perimeter_m": "36", "basement_depth_m": "1.5",
        "ground_conductivity_w_mk": "1", "wall_thickness_m": "0.3",
        "interior_surface_resistance_m2k_w": "0.2", "floor_resistance_m2k_w": "1.6",
        "exterior_surface_resistance_m2k_w": "0.1", "wall_interior_surface_resistance_m2k_w": "0.1",
        "wall_resistance_m2k_w": "2", "wall_exterior_surface_resistance_m2k_w": "0.1",
        "periodic_penetration_method": "H.1_table", "periodic_soil_category": "clay_silt"}),
    ("shared_80m2_reference_operands", {
        "area_m2": "80", "exposed_perimeter_m": "36", "basement_depth_m": "1.5",
        "wall_thickness_m": "0.35", "ground_conductivity_w_mk": "1.5",
        "ground_volumetric_capacity_j_m3k": "1800000",
        "floor_resistance_m2k_w": "3.0046031746031746",
        "wall_resistance_m2k_w": "3.0446031746031746"}),
]


def source_operands(overrides=None):
    return {**BASE, **(overrides or {})}


def coefficients(raw):
    """Return independently evaluated H.8/H.9 terms in W/K at 60 digits.

    The reciprocal thickness and attenuation in H.8 simplify to
    sqrt(2)/sqrt((d+delta)^2+d^2), since equivalent thickness is positive.
    Natural logarithms in H.9 are evaluated as differences of logarithms;
    no production helper or rounded vendor coefficient is an oracle input.
    """
    with localcontext() as ctx:
        ctx.prec = 60
        def d(key):
            value = Decimal(str(raw[key]))
            if not value.is_finite():
                raise ValueError("Non-finite H.7 operand: " + key)
            return value

        area, perimeter, depth = d("area_m2"), d("exposed_perimeter_m"), d("basement_depth_m")
        conductivity = d("ground_conductivity_w_mk")
        if min(area, perimeter, conductivity) <= 0 or depth < 0:
            raise ValueError("H.7 requires positive area, perimeter, conductivity and nonnegative depth")
        floor_thickness = d("wall_thickness_m") + conductivity * sum(
            (d(k) for k in ("interior_surface_resistance_m2k_w", "floor_resistance_m2k_w", "exterior_surface_resistance_m2k_w")), Decimal(0))
        wall_thickness = conductivity * sum(
            (d(k) for k in ("wall_interior_surface_resistance_m2k_w", "wall_resistance_m2k_w", "wall_exterior_surface_resistance_m2k_w")), Decimal(0))
        if min(floor_thickness, wall_thickness) <= 0:
            raise ValueError("H.7 equivalent thicknesses must be positive")
        method = raw["periodic_penetration_method"]
        if method == "H.1_equation":
            capacity = d("ground_volumetric_capacity_j_m3k")
            if capacity <= 0:
                raise ValueError("H.1 soil volumetric capacity must be positive")
            penetration = (Decimal("31500000") * conductivity / (PI * capacity)).sqrt()
        elif method == "H.1_table":
            penetration = Decimal(TABLE_DEPTHS[raw["periodic_soil_category"]])
        else:
            raise ValueError("Unknown explicit periodic penetration method")
        internal = []
        for surface_area, thickness in ((area, floor_thickness), (depth * perimeter, wall_thickness)):
            internal.append(Decimal(2).sqrt() * surface_area * conductivity /
                            (((thickness + penetration) ** 2 + thickness ** 2).sqrt()))
        floor_attenuation = (-depth / penetration).exp()
        outside_floor = Decimal("0.37") * perimeter * conductivity * floor_attenuation * (
            (floor_thickness + penetration).ln() - floor_thickness.ln())
        outside_wall = Decimal("0.74") * perimeter * conductivity * (1 - floor_attenuation) * (
            (wall_thickness + penetration).ln() - wall_thickness.ln())
        return dict(
            equivalent_floor_thickness_m=+floor_thickness,
            equivalent_wall_thickness_m=+wall_thickness,
            periodic_penetration_depth_m=+penetration,
            internal_floor_w_k=+internal[0], internal_wall_w_k=+internal[1],
            external_floor_w_k=+outside_floor, external_wall_w_k=+outside_wall,
            internal_total_w_k=internal[0] + internal[1],
            external_total_w_k=outside_floor + outside_wall,
        )


def fixture_cases():
    return [dict(id=case_id, inputs=source_operands(changes),
                 expected={key: str(value) for key, value in coefficients(source_operands(changes)).items()})
            for case_id, changes in CASE_OVERRIDES]
