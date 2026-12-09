"""Numerical, per-object manual inputs. The editor and the compiler share these field definitions."""

import math

DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
TITLES = {
    "wall": "Stěny",
    "window": "Okna a stínění",
    "door": "Dveře",
    "roof": "Střechy",
    "ground": "Podlaha na zemině",
}
SINGULAR = {
    "wall": "Stěna",
    "window": "Okno",
    "door": "Dveře",
    "roof": "Střecha",
    "ground": "Podlaha na zemině",
}
MASS = {
    "I": "Na vnitřní straně",
    "E": "Na vnější straně",
    "IE": "Na obou površích",
    "D": "Rozložená",
    "M": "Uprostřed",
}
ZONE = {
    "air_capacity_wh_m3k": (0.34, "Objemová kapacita vzduchu", "Wh/(m³·K)", 0.001, 1),
    "internal_convective_fraction": (0.5, "Konvekční podíl vnitřních zisků", "", 0, 1),
    "solar_convective_fraction": (0.1, "Konvekční podíl solárních zisků", "", 0, 1),
    "heating_convective_fraction": (0.4, "Konvekční podíl vytápění", "", 0, 1),
    "sky_temperature_difference_k": (11, "Rozdíl teploty vzduchu a oblohy", "K", 0, 50),
    "initial_temperature_c": (20, "Počáteční teplota", "°C", -50, 80),
    "hri_w_m2k": (5.13, "Vnitřní sálavý přestup pro všechny plochy", "W/(m²·K)", 0.01, 100),
}


def prop(key, label, default, unit="", low=0, high=1, choices=None):
    return dict(key=key, label=label, default=default, unit=unit, min=low, max=high, choices=choices)


def fields(kind):
    exposed = kind != "ground"
    result = []
    if kind == "window":
        result.extend(
            [
                prop("glazing_g", "Solární faktor skla g", "glazing_g"),
                prop("glazed_fraction", "Podíl skla v otvoru", "glazed_fraction"),
                prop("incidence_factor", "Optická korekce skla", "incidence_factor"),
                prop("fixed_shading", "Faktor pevného stínění", "fixed_shading"),
                prop("blind_factor", "Propustnost zatažené clony", 1),
            ]
        )
    if kind in ("wall", "roof", "ground"):
        prefix = "floor" if kind == "ground" else kind
        result.extend(
            [
                prop(
                    "capacity_j_m2k",
                    "Plošná tepelná kapacita",
                    prefix + "_capacity_j_m2k",
                    "J/(m²·K)",
                    0,
                    1e7,
                ),
                prop("mass_class", "Poloha akumulační hmoty", "I", choices=MASS),
            ]
        )
        if exposed:
            result.append(prop("solar_absorptance", "Pohltivost povrchu", kind + "_solar_absorptance"))
    if exposed:
        result.append(prop("sky_view", "Podíl viditelné oblohy", 1 if kind == "roof" else 0.5))
    result.append(
        prop(
            "hci_w_m2k",
            "Přestup uvnitř · konvekce",
            {"roof": 5, "ground": 0.7}.get(kind, 2.5),
            "W/(m²·K)",
            0.001,
            100,
        )
    )
    if exposed:
        result.extend(
            [
                prop("hce_w_m2k", "Přestup venku · konvekce", 20, "W/(m²·K)", 0.001, 500),
                prop("hre_w_m2k", "Přestup venku · sálání", 4.14, "W/(m²·K)", 0.001, 100),
            ]
        )
    return result


def number(raw, label, low, high):
    try:
        n = float(str(raw).replace(" ", "").replace(",", "."))
        if math.isfinite(n) and low <= n <= high:
            return n
    except ValueError:
        pass
    raise ValueError(f"{label} – zadejte hodnotu v rozsahu {low:g} až {high:g}.")


def name(row, fallback):
    name = str(row.get("name") or "").strip() or fallback
    if len(name) > 100:
        raise ValueError("Označení prvku může mít nejvýše 100 znaků.")
    return name


def compile_surface(row, index, values):
    from . import comparison as cp

    kind = row.get("kind")
    if kind not in TITLES:
        raise ValueError("Neznámý typ konstrukce.")
    title = name(row, f"{SINGULAR[kind]} {index}")
    info = {"name": title}
    for f in fields(kind):
        k, default = f["key"], f["default"]
        val = row.get(k)
        if val in (None, ""):
            val = values.get(default, default)
        if f["choices"]:
            if val not in f["choices"]:
                raise ValueError(f"{title} – neznámá poloha akumulační hmoty.")
            info[k] = val
        else:
            info[k] = number(val, title + " · " + f["label"], f["min"], f["max"])
    orientation = row.get("orientation")
    if kind in ("ground", "roof"):
        if orientation != "horizontal" or row.get("azimuth_deg") not in ("", None):
            raise ValueError(f"{title} – deska a plochá střecha mají vodorovnou orientaci.")
        info.update(azimuth_deg=0, tilt_deg=0)
    else:
        if orientation not in DIRECTIONS:
            raise ValueError(f"{title} – chybí světová strana.")
        azimuth = row.get("azimuth_deg")
        azimuth = (
            cp.ORIENTATIONS[orientation]
            if azimuth in (None, "")
            else number(azimuth, title + " · azimut", 0, 360) % 360
        )
        orientation = DIRECTIONS[int((azimuth + 22.5) // 45) % 8]
        info.update(azimuth_deg=azimuth, tilt_deg=90)
    rsi = 1 / (info["hci_w_m2k"] + values["hri_w_m2k"])
    rse = 0 if kind == "ground" else 1 / (info["hce_w_m2k"] + info["hre_w_m2k"])
    if row.get("layers"):
        if (
            kind not in ("ground", "roof", "wall")
            or not isinstance(row["layers"], list)
            or len(row["layers"]) > 40
        ):
            raise ValueError(
                f"{title} – skladbu lze zadat jen pro stěnu, střechu a podlahu, nejvýše 40 vrstev."
            )
        layers = []
        for i, layer in enumerate(row["layers"], 1):
            ident = f"{title} · vrstva {i}"
            d = number(layer.get("mm"), ident + " · tloušťka v mm", 0.001, 10000)
            lam = number(layer.get("lambda"), ident + " · vodivost", 0.0001, 1000)
            layers.append(
                dict(name=name(layer, f"Vrstva {i}"), mm=d, conductivity=lam, resistance=d / 1000 / lam)
            )
        info["layers"] = layers
        u = 1 / (rsi + math.fsum(l["resistance"] for l in layers) + rse)
    else:
        u = number(row.get("u"), title + " · U", 0.001, 10)
    if not 0 < 1 / u - rsi - rse <= 200 or u > 10:
        raise ValueError(f"{title} – zadané U a přestupy neodpovídají platnému tepelnému odporu.")
    return cp.Element(
        kind=kind,
        orientation=orientation,
        area=number(row.get("area"), title + " · plocha", 0.0001, 1e5),
        u=u,
    ), info


def compile_bridges(rows, area):
    if not rows:
        raise ValueError("Tepelné vazby – přidejte alespoň jednu vazbu.")
    result = []
    for i, item in enumerate(rows, 1):
        title = name(item, f"Vazba {i}")
        kind = item.get("kind")
        if kind not in ("linear", "point"):
            raise ValueError("Zvolte druh tepelné vazby.")
        count = number(item.get("quantity"), title + " · délka nebo počet", 0.0001, 1e6)
        if kind == "point" and not count.is_integer():
            raise ValueError(f"{title} – počet bodových vazeb musí být celé číslo.")
        factor = number(item.get("factor"), title + " · činitel prostupu tepla", -100, 100)
        result.append(dict(name=title, kind=kind, quantity=count, factor=factor, conductance=count * factor))
    delta = math.fsum(r["conductance"] for r in result) / area
    if not 0 <= delta <= 1:
        raise ValueError("Výsledná přirážka tepelných vazeb je mimo rozsah 0 až 1 W/(m²·K).")
    return result, delta


def lighting(rows):
    results = []
    for i, item in enumerate(rows, 2):
        title = name(item, f"Osvětlení {i}")
        result = {"name": title}
        for key, label, low, high in LIGHT_FIELDS:
            result[key] = number(item.get(key), title + " · " + label, low, high)
        results.append(result)
    return results


LIGHT_FIELDS = [
    ("lit_area", "Plocha [m²]", 0.01, 1e5),
    ("illuminance_lx", "Osvětlenost [lx]", 0.01, 2000),
    ("lighting_w_m2_lx", "Příkon [W/(m²·lx)]", 0.00001, 10),
    ("light_type_factor", "Typ svítidla", 0.001, 10),
    ("light_control_factor", "Řízení", 0.001, 1),
    ("light_maintenance_factor", "Údržba", 0.001, 1),
    ("light_daylight_factor", "Denní světlo", 0.001, 1),
]


def lighting_total(schedule, options):
    return schedule.lit_area + math.fsum(x["lit_area"] for x in options.get("lighting_parts", []))
