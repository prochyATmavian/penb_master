"""One definition per follow-up. Units in the interview are not always the kernel units."""

YES = {"yes": "Ano", "no": "Ne"}
PV = ("renewables.pv", ["yes"])
BATTERY = ("renewables.battery", ["yes"])
WATER = ("dhw.kind", ["central", "local", "mixed"])
BALANCED = ("ventilation.kind", ["mechanical"])


def followups(field):
    def number(key, parent, label, unit, low, high, hint):
        return field(key, label, unit=unit, when=parent, low=low, high=high, hint=hint)

    def switch(key, parent, label, hint, choices=YES):
        return field(key, label, when=parent, choices=choices, hint=hint)

    return [
        switch("heating.fuel", ("heating.kind", ["solid"]), "Čím se v kotli topí?",
               "Vyberte palivo používané pro vytápění. Pro kombinaci zdrojů zvolte v předchozí otázce více zdrojů.",
               {"wood": "Kusové dřevo", "pellets": "Dřevěné pelety", "coal": "Uhlí"}),
        number("heating.cop", ("heating.kind", ["pump"]), "Jaký topný faktor má tepelné čerpadlo?",
               "COP", 0.01, 15, "V technickém listu najděte údaj COP pro vytápění. Například 3,5. Výkon v kW je jiný údaj."),
        number("heating.efficiency", ("heating.kind", ["gas", "solid"]), "Jakou účinnost má kotel při vytápění?",
               "%", 0.1, 120, "Hledejte sezónní účinnost vztaženou k výhřevnosti paliva. Například 92. Pokud znáte jen výkon v kW, zvolte odhad."),
        number("cooling.eer", ("cooling.present", ["yes"]), "Jak účinně klimatizace chladí?",
               "EER", 0.01, 20, "Na štítku hledejte EER, například 3,2. Jde o poměr chladicího výkonu k příkonu při stejných podmínkách."),
        number("ventilation.sfp", ("ventilation.kind", ["extract", "mechanical"]),
               "Jaký měrný příkon má jeden ventilátor?", "W·s/m³", 0.01, 10000,
               "Hledejte SFP v projektu větrání. Pokud znáte jen výkon ve wattech, zvolte odhad."),
        switch("ventilation.recovery", BALANCED, "Ohřívá se čerstvý vzduch teplem z odváděného vzduchu?",
               "Této funkci se říká rekuperace. Obvykle ji najdete v popisu větrací jednotky."),
        number("ventilation.recovery_pct", ("ventilation.recovery", ["yes"]),
               "Jak účinná je rekuperace?", "%", 0.1, 100,
               "Opište teplotní účinnost z listu větrací jednotky. Pro 80 % zadejte 80."),
        number("dhw.hot_c", WATER, "Na jakou teplotu ohříváte vodu na mytí?", "°C", 10, 90,
               "Použijte nastavení ohřívače před smícháním se studenou vodou."),
        switch("dhw.tank", WATER, "Uchovává se teplá voda v zásobníku?",
               "Bojler má zásobník. Průtokový ohřívač bez nádrže ohřívá vodu až po otevření kohoutku."),
        number("dhw.storage_l", ("dhw.tank", ["yes"]), "Kolik litrů vody zásobníky celkem pojmou?",
               "l", 0.01, 100000, "Sečtěte objemy na štítcích všech zásobníků teplé vody pro mytí."),
        switch("dhw.pipe_operation", ("dhw.kind", ["central"]),
               "Kdy zůstává potrubí s teplou vodou teplé?",
               "Pokud oběhové čerpadlo běží trvale, vyberte celý den. Bez cirkulace bývá potrubí teplé jen při odběru.",
               {"continuous": "Celý den", "draw_hours": "Jen v době odběru vody"}),
        switch("renewables.layout", PV, "Jak jsou panely zapojené a co se děje s přebytky?",
               "Běžné zapojení má jeden sklon a směr. Výpočet počítá vlastní spotřebu domu a případnou baterii, přetokům nepřipisuje úsporu.",
               {"single": "Jeden směr, vlastní spotřeba a případné přetoky",
                "complex": "Více směrů, přímý ohřev vody, sdílení nebo jiné zapojení"}),
        number("renewables.inverter_kw", PV, "Jaký výkon má střídač fotovoltaiky?", "kW", 0.001, 100000,
               "Na štítku střídače hledejte jmenovitý výstupní výkon AC. Při více střídačích výkony sečtěte."),
        number("renewables.tilt", PV, "Jaký sklon mají panely vůči vodorovné rovině?", "°", 0, 90,
               "Vodorovné panely mají 0°, svislé 90°. Při více sklonech uveďte hlavní část a ostatní popište níže."),
        number("renewables.azimuth", PV, "Na kterou světovou stranu panely míří?", "°", 0, 359.999,
               "Sever je 0°, východ 90°, jih 180° a západ 270°. Při více směrech uveďte hlavní část a ostatní popište níže."),
        number("renewables.performance_pct", PV, "Jaký je výkonnostní poměr fotovoltaiky?", "%", 0.1, 100,
               "V projektu hledejte hodnotu PR po započtení ztrát celé soustavy. Hodnotu 0,82 zadejte jako 82."),
        switch("renewables.battery", PV, "Ukládá se elektřina z panelů do baterie?",
               "Počítá se bateriové úložiště připojené k fotovoltaice tohoto domu."),
        number("renewables.battery_kwh", BATTERY, "Kolik energie se dá z baterie využít?", "kWh", 0.001, 1000000,
               "V technickém listu hledejte využitelnou kapacitu. U více modulů ji sečtěte."),
        number("renewables.battery_kw", BATTERY, "Jaký trvalý výkon má baterie při nabíjení a vybíjení?",
               "kW", 0.001, 100000, "Pro společný limit použijte nižší z obou trvalých výkonů. Krátkodobou špičku vynechte."),
        number("renewables.charge_pct", BATTERY, "Jaká je účinnost nabíjení baterie?", "%", 0.1, 100,
               "Zadejte účinnost samotného nabíjení. Pokud máte jen účinnost celého cyklu, uveďte ji v popisu a zde zvolte odhad."),
        number("renewables.discharge_pct", BATTERY, "Jaká je účinnost vybíjení baterie?", "%", 0.1, 100,
               "Zadejte účinnost samotného vybíjení. Účinnost celého cyklu zahrnuje i nabíjení."),
    ]


# Interview key -> (native operand, manual field, divisor for the native model).
# Zone-specific ventilation operands are attached to the actual ventilated zones below.
TARGETS = {
    "heating.fuel": ("heating/heating/carrier", "carrier", 1),
    "heating.cop": ("heating/heating/performance", "heating_cop", 1),
    "heating.efficiency": ("heating/heating/performance", "heating_generation_pct", 100),
    "cooling.eer": ("cooling/cooling_eer", "cooling_eer", 1),
    "ventilation.sfp": ("zones/fan_sfp_ws_m3", "vent_sfp", 1),
    "ventilation.recovery": ("zones/heat_recovery_efficiency", None, 1),
    "ventilation.recovery_pct": ("zones/heat_recovery_efficiency", "vent_recovery", 100),
    "dhw.hot_c": ("dhw/hot_water/hot_c", "hot_water_c", 1),
    "dhw.tank": ("dhw/hot_water/storage_l", None, 1),
    "dhw.storage_l": ("dhw/hot_water/storage_l", "storage_l", 1),
    "dhw.pipe_operation": ("dhw/hot_water/pipe_loss_operation", "pipe_loss_operation", 1),
    "renewables.layout": ("renewables/pv", None, 1),
    "renewables.pv_kwp": ("renewables/pv/capacity_kwp", "installed_pv_kwp", 1),
    "renewables.inverter_kw": ("renewables/pv/inverter_kw", "installed_pv_inverter", 1),
    "renewables.azimuth": ("renewables/pv/azimuth_deg", "installed_pv_azimuth", 1),
    "renewables.tilt": ("renewables/pv/tilt_deg", "installed_pv_tilt", 1),
    "renewables.performance_pct": ("renewables/pv/performance_ratio", "installed_pv_ratio", 100),
    "renewables.battery": ("renewables/pv/battery_kwh", "battery_mode", 1),
    "renewables.battery_kwh": ("renewables/pv/battery_kwh", "battery_kwh", 1),
    "renewables.battery_kw": ("renewables/pv/battery_power_kw", "battery_kw", 1),
    "renewables.charge_pct": ("renewables/pv/charge_efficiency", "battery_charge", 100),
    "renewables.discharge_pct": ("renewables/pv/discharge_efficiency", "battery_discharge", 100),
}

GATES = {"renewables.battery", "dhw.tank", "ventilation.recovery"}
RATIO_FIELDS = {"installed_pv_ratio", "battery_charge", "battery_discharge"}


def manual_values(resolved):
    values = {}
    for key, (_, manual, divisor) in TARGETS.items():
        if manual and key in resolved:
            value = resolved[key]
            values[manual] = value / divisor if manual in RATIO_FIELDS else value
    if resolved.get("dhw.tank") == "no":
        values["storage_l"] = 0
    if resolved.get("ventilation.recovery") == "no":
        values["vent_recovery"] = 0
    return values


def native_values(raw, resolved):
    """Apply typed answers after conversion. Return exact paths for the source ledger."""
    paths = {}
    if resolved.get("renewables.pv") == "no":
        calculation = raw["renewables"].get("calculation", {})
        if "pv" in calculation:
            calculation["pv"] = {"capacity_kwp": 0}
    if resolved.get("renewables.battery") == "no":
        pv = raw["renewables"].setdefault("calculation", {}).setdefault("pv", {})
        for key in ("battery_subsystem", "battery_power_kw", "charge_efficiency", "discharge_efficiency"):
            pv.pop(key, None)
    for key, (path, _, divisor) in TARGETS.items():
        if key not in resolved:
            continue
        group, *parts, prop = path.split("/")
        parent = raw[group].setdefault("calculation", {})
        value = resolved[key]
        if key == "renewables.layout":
            value = None  # The layout is represented by the completed PV object.
        elif key in GATES:
            value = 0 if value == "no" else None
        elif divisor != 1:
            value /= divisor
        if group == "zones":
            active = {z: row for z, row in parent["zones"].items() if row.get("mechanical_ventilation")}
            if not active:
                raise ValueError("Chybí přiřazení ventilátorů k větraným místnostem.")
            paths[key] = []
            for zid, row in active.items():
                if value is not None:
                    row[prop] = value
                paths[key].append("/group/zones/calculation/zones/" + zid.replace("~","~0").replace("/","~1") + "/" + prop)
            continue
        for part in parts:
            parent = parent.setdefault(part, {})
        if value is not None:
            parent[prop] = value
        paths[key] = ["/group/" + group + "/calculation/" + "/".join([*parts, prop])]
    return paths


def installed_pv(values):
    """Only the fully specified, single-plane case fits the one-zone facade model."""
    if values.get("renewables.pv") != "yes" or values.get("renewables.layout") != "single":
        return {}
    plant = {k:v for k,v in manual_values(values).items() if k.startswith(("installed_pv_", "battery_"))}
    required = {"installed_pv_kwp", "installed_pv_inverter", "installed_pv_azimuth",
                "installed_pv_tilt", "installed_pv_ratio", "battery_mode"}
    if plant.get("battery_mode") == "yes":
        required.update(("battery_kwh", "battery_kw", "battery_charge", "battery_discharge"))
    if not required <= plant.keys():
        return {}
    return dict(pv_mode="yes", **plant)
