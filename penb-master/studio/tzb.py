"""Existing plant for the one-zone editor. Proposed measures have separate inputs."""

from backend.penb_assessment_models import HeatingSupply, Photovoltaic
from backend import penb_climate, penb_solar

SOURCES = {
    "district_other": "Dálkové teplo · ostatní soustavy",
    "district_efficient_other": "Dálkové teplo · účinná soustava",
    "district_renewable_over_80": "Dálkové teplo · více než 80 % OZE",
    "gas": "Zemní plyn",
    "electricity": "Přímá elektřina",
    "heat_pump": "Tepelné čerpadlo",
    "wood": "Kotel na dřevo",
    "pellets": "Kotel na pelety",
    "coal": "Kotel na uhlí",
    "lpg": "Kotel na LPG",
    "fuel_oil": "Kotel na topný olej",
}
VENT = {
    "natural": "Přirozené větrání",
    "extract": "Nucený odtah",
    "mechanical": "Rovnotlaké větrání",
}
DEFAULTS = dict(
    vent_mode="natural",
    vent_sfp=600,
    vent_recovery=0,
    vent_flow_mode="profile",
    cooling_mode="no",
    cooling_setpoint_c=26,
    cooling_eer=3,
    cooling_emission=1,
    cooling_distribution=1,
    cooling_convective_fraction=1,
    pv_mode="no",
    installed_pv_tilt=30,
    installed_pv_azimuth=180,
    installed_pv_ratio=0.82,
    battery_mode="no",
    battery_charge=0.95,
    battery_discharge=0.95,
    source_mode="single",
    backup_auxiliary_w=0,
)


def visible(condition, values):
    if not condition:
        return True
    key, test, *rest = condition
    v = values.get(key, "")
    if key == "dhw_carrier" and v == "same":
        v = values.get("carrier")
    match = (
        str(v).startswith("district_")
        if test == "district_*"
        else v != test[1:]
        if test.startswith("!")
        else v == test
    )
    return match and visible(rest, values)


def sections(section, field, ratio):
    mech = ["vent_mode", "!natural"]
    cold = ["cooling_mode", "yes"]
    pv = ["pv_mode", "yes"]
    bat = pv + ["battery_mode", "yes"]
    return [
        section(
            "ventilation",
            "Větrání",
            field("vent_mode", "Způsob větrání", choices=VENT),
            field(
                "vent_flow_mode",
                "Průtok venkovního vzduchu",
                choices={
                    "profile": "Podle profilu užívání Obyt1",
                    "fixed": "Stálý průtok po celý rok",
                },
                when=mech,
            ),
            field(
                "vent_flow",
                "Stálý průtok",
                "m³/h",
                low=0.01,
                high=1e6,
                when=mech + ["vent_flow_mode", "fixed"],
            ),
            field(
                "vent_sfp",
                "Měrný příkon jednoho ventilátoru",
                "W·s/m³",
                low=0.01,
                high=10000,
                when=mech,
            ),
            field(
                "vent_recovery",
                "Účinnost rekuperace",
                "%",
                high=100,
                when=["vent_mode", "mechanical"],
            ),
            hint="Odtah používá jeden ventilátor, rovnotlaké větrání dva. Pro větrání bez rekuperace ponechte 0 %. Infiltrace se zadává v oddílu Zóna a geometrie.",
        ),
        section(
            "cooling",
            "Chlazení",
            field(
                "cooling_mode",
                "Instalované chlazení",
                choices={"no": "Bez chlazení", "yes": "Elektrické chlazení"},
            ),
            field(
                "cooling_capacity_kw",
                "Dostupný chladicí výkon",
                "kW",
                low=0.001,
                high=1e5,
                when=cold,
            ),
            field(
                "cooling_setpoint_c",
                "Požadovaná teplota",
                "°C",
                low=20.1,
                high=40,
                when=cold,
            ),
            field("cooling_eer", "Chladicí faktor EER", low=0.01, high=20, when=cold),
            ratio("cooling_distribution", "Účinnost rozvodů", low=0.001, when=cold),
            ratio("cooling_emission", "Účinnost sdílení", low=0.001, when=cold),
            ratio("cooling_convective_fraction", "Konvekční podíl chlazení", when=cold),
            hint="Chlazení obsluhuje celou zónu. Účinnosti a podíly jsou v rozsahu 0 až 1.",
        ),
        section(
            "pv",
            "Fotovoltaika a baterie",
            field(
                "pv_mode",
                "Stávající FVE",
                choices={"no": "Bez fotovoltaiky", "yes": "Instalovaná fotovoltaika"},
            ),
            field(
                "installed_pv_kwp", "Výkon panelů", "kWp", low=0.001, high=1e5, when=pv
            ),
            field(
                "installed_pv_inverter",
                "Výkon střídače",
                "kW",
                low=0.001,
                high=1e5,
                when=pv,
            ),
            field("installed_pv_tilt", "Sklon panelů", "°", high=90, when=pv),
            field("installed_pv_azimuth", "Azimut od severu", "°", high=360, when=pv),
            ratio("installed_pv_ratio", "Výkonnostní poměr FVE", low=0.001, when=pv),
            field(
                "battery_mode",
                "Bateriové úložiště",
                choices={"no": "Bez baterie", "yes": "S baterií"},
                when=pv,
            ),
            field(
                "battery_kwh",
                "Využitelná kapacita",
                "kWh",
                low=0.001,
                high=1e6,
                when=bat,
            ),
            field(
                "battery_kw",
                "Nabíjecí a vybíjecí výkon",
                "kW",
                low=0.001,
                high=1e5,
                when=bat,
            ),
            ratio("battery_charge", "Účinnost nabíjení", low=0.001, when=bat),
            ratio("battery_discharge", "Účinnost vybíjení", low=0.001, when=bat),
            hint="Jedna orientace panelů. Hodinová výroba pokrývá spotřebu technických systémů. Přetoky nemají energetický kredit. Plánovanou FVE zadejte v Opatřeních.",
        ),
    ]


def source_fields(field, pct):
    dual = ["source_mode", "!single"]
    return [
        field(
            "source_mode",
            "Zapojení zdrojů",
            choices={
                "single": "Jeden zdroj",
                "priority": "Dva zdroje · druhý při špičce",
                "parallel": "Dva zdroje · podle poměru výkonů",
            },
        ),
        field(
            "primary_kw",
            "Dostupný výkon prvního zdroje",
            "kW",
            low=0.001,
            high=1e6,
            when=dual,
        ),
        field("backup_carrier", "Druhý zdroj vytápění", choices=SOURCES, when=dual),
        field(
            "backup_kw",
            "Dostupný výkon druhého zdroje",
            "kW",
            low=0.001,
            high=1e6,
            when=dual,
        ),
        pct(
            "backup_pct",
            "Účinnost druhého zdroje",
            when=dual + ["backup_carrier", "!heat_pump"],
        ),
        field(
            "backup_cop",
            "COP druhého zdroje",
            low=1,
            high=15,
            when=dual + ["backup_carrier", "heat_pump"],
        ),
        field(
            "backup_auxiliary_w",
            "Pomocný příkon druhého zdroje",
            "W",
            high=1e5,
            when=dual,
        ),
    ]


def fuel(source):
    return "electricity" if source == "heat_pump" else source


def generator(source):
    if source.startswith("district_"):
        return "district"
    return {"electricity": "resistance", "heat_pump": "heat_pump"}.get(source, "boiler")


def heating_kind(source):
    return {"district": "district", "resistance": "electric", "heat_pump": "pump"}.get(
        generator(source),
        "gas"
        if source == "gas"
        else "solid"
        if source in ("wood", "pellets", "coal")
        else "multiple",
    )


def options(groups, data):
    keys = {
        f["key"]
        for g in groups
        if g["key"] in ("ventilation", "cooling", "pv", "heating")
        for f in g["fields"]
    }
    out = {
        k: data[k]
        for k in keys
        if k in data
        and (
            k.startswith(("vent_", "cooling_", "installed_", "battery_", "backup_"))
            or k in ("pv_mode", "source_mode", "primary_kw", "heating_cop")
        )
    }
    water = data["carrier"] if data["dhw_carrier"] == "same" else data["dhw_carrier"]
    out.update(
        heating_source=data["carrier"], dhw_source=water, dhw_carrier=fuel(water)
    )
    if water == "heat_pump":
        out["dhw_cop"] = data["dhw_cop"]
    return out


def supply(opt, main_performance, basis):
    if opt.get("source_mode", "single") == "single":
        return None

    def source(name, code, power, performance, aux):
        kind = generator(code)
        return dict(
            id=name,
            source_basis=basis,
            dedicated_to_heating=True,
            kind=kind,
            carrier=fuel(code),
            performance=performance,
            performance_basis={"boiler": "net_calorific_value", "heat_pump": "cop"}.get(
                kind, "delivered_heat_ratio"
            ),
            available_power_kw=power,
            auxiliary_active_w=aux,
            auxiliary_operation="continuous_modulation_when_supplying",
        )

    backup = opt["backup_carrier"]
    perf = opt["backup_cop"] if backup == "heat_pump" else opt["backup_pct"] / 100
    return HeatingSupply(
        dispatch=opt["source_mode"],
        source_basis=basis,
        common_auxiliary_basis="heating.auxiliary_active_w_is_distribution_only",
        sources=[
            source("H1", opt["heating_source"], opt["primary_kw"], main_performance, 0),
            source("H2", backup, opt["backup_kw"], perf, opt["backup_auxiliary_w"]),
        ],
    )


def photovoltaic(o):
    if o.get("pv_mode") != "yes":
        return Photovoltaic()
    battery = {}
    if o.get("battery_mode") == "yes":
        battery = dict(
            battery_kwh=o["battery_kwh"],
            battery_power_kw=o["battery_kw"],
            charge_efficiency=o["battery_charge"],
            discharge_efficiency=o["battery_discharge"],
        )
    return Photovoltaic(
        capacity_kwp=o["installed_pv_kwp"],
        inverter_kw=o["installed_pv_inverter"],
        tilt_deg=o["installed_pv_tilt"],
        azimuth_deg=o["installed_pv_azimuth"] % 360,
        performance_ratio=o["installed_pv_ratio"],
        **battery,
    )


def radiation(pv, albedo):
    return penb_solar.mpo_perez(
        penb_climate.hourly(),
        {"pv": dict(azimuth_deg=pv.azimuth_deg, tilt_deg=pv.tilt_deg)},
        albedo=albedo,
    )["planes"]["pv"]
