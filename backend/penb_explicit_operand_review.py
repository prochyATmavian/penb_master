"""Keep explicit operand accounting separate from whole-method acceptance.

The new preparation contracts check units, ownership and literal equations.
They do not independently accept a national nodal convention or an externally
provided basement spatial decomposition. No caller-supplied approval removes
these calculation gaps. Legacy configurations have exactly no extra rows.
"""
from __future__ import annotations


def gaps(configuration, *, compiled=None, calculated=None):
    result = []
    inventory = getattr(configuration, 'internal_mass_inventories_by_role', None)
    packages = getattr(configuration, 'ground_property_packages_by_role', None)
    native = []
    if isinstance(compiled, dict):
        native.append(compiled.get('actual'))
        for role in ('reference', 'reference_requirement'):
            row = compiled.get(role)
            native.append(row.get('case') if isinstance(row, dict) else row)
    if isinstance(calculated, dict):
        for row in (calculated.get('cases') or {}).values():
            if isinstance(row, dict):native.append(row.get('physical_input'))
    packages_used = bool(packages) or any(
        getattr(zone, 'ground_source_packages', None)
        for case in native if case is not None
        for zone in getattr(case, 'zones', ()))
    if inventory:
        result.append(dict(id='explicit_internal_mass_method', scope='calculation',
            reason='Výslovný inventář hmoty ověřuje jednotky a vyloučení dvojího započtení; jeho konkrétní vložení do hodinového modelu ještě potřebuje nezávislou normovou přejímku.',
            required_next_step='Ověřit zvolenou referenční reprezentaci na zdrojově určených uzlech a nezávislém přechodovém výpočtu.',
            accounting_contract_is_method_acceptance=False))
    if packages_used:
        result.append(dict(id='explicit_ground_package_method', scope='calculation',
            reason='Výslovný zemní balíček ověřuje dodané operandy a jejich spotřebu; tím ještě není nezávisle ověřeno prostorové rozdělení suterénu ani celý navazující hodinový model.',
            required_next_step='Nezávisle ověřit zdrojově doložené rozdělení a přechodovou odezvu skutečně použitého zemního balíčku.',
            accounting_contract_is_method_acceptance=False))
    if getattr(configuration,'detailed_thermal_bridges',None) is not None:
        result.append(dict(id='detailed_thermal_bridge_used_chain',scope='calculation',
            reason='Podrobný soupis vazeb je zapojený do skutečného modelu a samostatné reference; celý použitý řetězec s jeho zdrojovými detaily ještě vyžaduje nezávislou přejímku ve fáziB.',
            required_next_step='Po dokončení funkčního rozsahu ověřit skutečný zdrojový soupis, jeho úplnost, rozměry a souhlas ročních výsledků i obálkového ukazatele.',
            accounting_contract_is_method_acceptance=False))
    shutters=any(getattr(c,'thermal_shutter',None) is not None
        for c in getattr(configuration,'constructions',{}).values()) or any(
        getattr(s,'thermal_shutter',None) is not None for case in native if case is not None
        for zone in getattr(case,'zones',()) for s in getattr(zone,'surfaces',()))
    if shutters:
        result.append(dict(id='hourly_shutter_used_chain',scope='calculation',
            reason='Hodinový odpor a solární účinek okenice mají samostatné komponentové ověření; tím není přijata úplná použitá kombinace zón, referencí, osvětlení a soustav.',
            required_next_step='Ve fáziB prověřit celý skutečný časový vstup, sluneční/denní světlo a odpovídající nezávislé reference na shodných doložených podmínkách.',
            accounting_contract_is_method_acceptance=False))
    return result
