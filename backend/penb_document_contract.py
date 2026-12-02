"""Content contract for a client PENB, independent of calculation acceptance.

The ledger witness below does not call the presentation mapper. It checks
the operands in kWh; presentation has MWh/year and kWh/(m² year). A matching
document is never used to accept an unverified physical method or ENEX import.
"""
from copy import deepcopy
import hashlib
import json
import math

VERSION = 'penb-client-document-contract-1'
TEMPLATE_VERSION = 'CZ264-Annex4-current-2024-09-01-layout-2'
CURRENT_TEMPLATE_SOURCE = dict(
    current_consolidation='Sb_2020_264_2024-09-01_IZ.pdf',
    official_url='https://e-sbirka.gov.cz/sb/2020/264',
    current_consolidation_sha256='da130924ddf434788f450919c860919b63e86202954e7e2e75b40280c6e161e8',
    graphic_sha256='3bdc654a67e3b5641a694f1ad0ae7a08939b5094ecf01abc4ff448fc82222dcc',
    protocol_sha256='cf82db384cdf6df379105869d97512a3141b9ea322e531875ba8c6ba119da840',
    locator='Aktuální informativní úplné znění po222/2024, příloha4 str.26–39; grafika27, protokol28–39',
    reviewed_on='2026-10-28',
    editorial_note='Ve zveřejněné předloze zůstal historický nadpis78/2013; aktuálnost ověřena exportem eSbírka a účinným konsolidovaným zněním264/2020, nikoli tímto nadpisem.',
    layout_required=['identity_header','two_columns','verbal_A_G_scale','nzeb_2022_verdict',
        'carrier_pie_legend','indicator_class_arrows','specialist_footer','protocol_A_K'])
SOURCE_URL = 'https://e-sbirka.gov.cz/sb/2020/264?zalozka=text'
SOURCE_LOCATOR = '§9(1)–(8), příloha 4; znění od 1. 9. 2024'
SECTION_TITLES = dict(A='Identifikační údaje', B='Celková dodaná energie',
    C='Neobnovitelná primární energie', D='Roční průběh dodané energie',
    E='Bilance tepelných toků', F='Obálka budovy', G='Technické systémy budovy',
    H='Opatření a alternativní systémy', I='Plnění požadavků',
    J='Ostatní údaje', K='Energetický specialista')
FIELD_MAP = {
    'A': ('configuration.document_data', 'energy_reference_area_m2'),
    'B': ('cases.actual.systems.carrier_end_uses_kwh',),
    'C': ('cases.actual.systems.primary_carrier_end_uses_kwh', 'cases.actual.systems.export_credit_kwh'),
    'D': ('cases.actual.systems.monthly',),
    'E': ('interior_gain_attribution.section_E',),
    'F': ('configuration.constructions', 'envelope_elements', 'envelope_actual'),
    'G': ('configuration.document_data.equipment_metadata', 'configuration.zones', 'cases.actual.systems'),
    'H': ('configuration.alternative_assessments', 'configuration.document_data.recommended_package', 'document_context.recommended_package'),
    'I': ('configuration.requirement_route', 'requirement_indicators'),
    'J': ('configuration.document_data.project_documentation', 'configuration.document_data.implementation_information_sources'),
    'K': ('protocol.signature_block',),
    'graphic': ('indicators.actual', 'cases.actual.systems.carriers', 'configuration.document_data'),
}
SIGNATURE_FIELDS = ('specialist','authorization_number','company','phone','email',
    'designated_person','designated_person_authorization_number','signature',
    'enex_record_number','issue_date','valid_until')


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),
        ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def _number(value, path):
    if type(value) not in (int,float) or not math.isfinite(value):
        raise ValueError('Chybí konečná číselná hodnota: '+path)
    return value


def _same(a,b,path):
    if not math.isclose(_number(a,path),_number(b,path),rel_tol=1e-9,abs_tol=1e-7):
        raise ValueError('Nesouhlasí nezávislý účetní přepočet: '+path)


class UnresolvedDhwCoverage(ValueError):
    pass


def _physical_dhw_zone_shares(book, operands, zones, sources, kwh_per_litre):
    rows=book.get('hourly',[])
    if len(rows)!=8760:
        raise ValueError('Fyzické rozdělení vyžaduje úplnou hodinovou bilanci zásobníku.')
    result={z:dict.fromkeys(sources,0.) for z in zones}
    gross=dict.fromkeys(sources,0.)
    for hour,row in enumerate(rows):
        if row['interval']!=hour+1:
            raise ValueError('Fyzické rozdělení má neplatnou časovou osu.')
        draws={z:operands[z]['dhw_l'][hour]*kwh_per_litre for z in zones
               if operands[z]['dhw_l'][hour]>0}
        useful=math.fsum(draws.values())
        outlet=_number(row['dhw_output_kwh'],'G.stratified_DHW.hourly_draw_port')
        if useful>outlet+1e-7:
            raise ValueError('Užitečný odběr překračuje fyzický hodinový výstup zásobníku.')
        if not draws and outlet==0:
            continue
        outputs=dict.fromkeys(sources,0.)
        for step in row.get('subintervals',(row,)):
            known = step.get('exclusive_draw_by_source')
            if known is None and step['dhw_output_kwh'] > math.fsum(
                    heater['simultaneous_dhw_heat_kwh'] for heater in step['heaters'])+1e-8:
                raise UnresolvedDhwCoverage('Chybí původ odběru tepla ze zásoby v dílčím kroku.')
            for sid,value in (known or {}).items():
                outputs[sid]+=value
            for heater in step['heaters']:
                outputs[heater['physical_source_id']]+=heater['simultaneous_dhw_heat_kwh']
        _same(math.fsum(outputs.values()),outlet,'G.stratified_DHW.hourly_source_draw')
        for sid,value in outputs.items():
            gross[sid]+=value
        if not draws:
            continue
        used=[sid for sid,value in outputs.items() if value>0]
        if len(used)==1:
            for zid,value in draws.items():
                result[zid][used[0]]+=value
        elif len(draws)==1 and abs(outlet-useful)<=1e-7:
            zid=next(iter(draws))
            for sid,value in outputs.items():
                result[zid][sid]+=value
        elif outlet-useful>1e-7:
            raise UnresolvedDhwCoverage('Ztráty při odběru z více zdrojů vyžadují doložené rozdělení.')
        else:
            raise UnresolvedDhwCoverage('Souběžný odběr více zón z více zdrojů vyžaduje doložené rozdělení.')
    origin=book.get('draw_origin')
    if origin is not None:
        for sid,value in gross.items():
            expected=origin['direct_correction_kwh_by_source'][sid]+origin['exclusive_stock_kwh_by_source'][sid]
            _same(value,expected,'G.stratified_DHW.source_zone_gross.'+sid)
    return result


def _bivalent_dhw_curve_witness(store, book, primary, backup):
    from .penb_stratified_dhw import StoreHeatPumpProfile

    raw=store.get('heat_pump_profiles',{}).get(primary)
    if raw is None or backup not in store['conversions']:
        raise ValueError('Bivalentní výjimka vyžaduje hlavní TČ a samostatný doplňkový zdroj ve stejné bilanci.')
    profile=StoreHeatPumpProfile.model_validate(raw)
    if profile.subinterval_conditions or profile.scheduled_steps:
        raise ValueError('Dílčí provozní body TČ vyžadují samostatné ověření bivalentní výjimky.')
    if profile.cycling_intervals:
        raise ValueError('Doložené provozní cykly nejsou normově přijatou metodou bivalentní výjimky.')
    if profile.performance_map is None or not isinstance(profile.operating_conditions,list):
        raise ValueError('Bivalentní výjimka vyžaduje doloženou hodinovou výkonovou křivku TČ.')
    heaters=store['layout']['heaters_in_priority_order']
    index=next(i for i,h in enumerate(heaters) if h['physical_source_id']==primary)
    if index>=next(i for i,h in enumerate(heaters) if h['physical_source_id']==backup):
        raise ValueError('Bivalentní výjimka vyžaduje pořadí hlavního TČ před doplňkovým zdrojem.')
    available=book['input']['available_source_heat_kwh'][primary]
    availability=store['available_fraction'][primary]
    rows=book['hourly']
    if len(rows)!=8760 or len(available)!=8760 or len(availability)!=8760:
        raise ValueError('Bivalentní výjimka vyžaduje úplnou hodinovou řadu výkonu a dodávky.')
    for i,row in enumerate(rows):
        point=profile.at(i)
        if row['interval']!=i+1 or availability[i]!=float(point.powered):
            raise ValueError('Hodinová dostupnost TČ odporuje doložené provozní ose.')
        limit=min(heaters[index]['thermal_power_kw'],point.full_load_output_kw) if point.powered else 0.
        _same(available[i],limit,'G.stratified_DHW.bivalent_capacity')
        port=row['heaters'][index]
        if port['physical_source_id']!=primary or not 0<=port['total_source_heat_kwh']<=limit+1e-8:
            raise ValueError('Tepelná dodávka TČ odporuje jeho výkonové křivce.')
    return dict(bivalent_primary_source_id=primary,bivalent_curve_hours=len(rows),
                bivalent_curve_source_basis=profile.performance_map.source_basis.model_dump(mode='json'),
                bivalent_rule='264/2020 Annex 5 D.1(2)')


def _declared_stratified_dhw_coverage(raw, cfg, operands, book, equipment, useful_kwh):
    from .penb_document import StratifiedDhwCoverage
    from .penb_energy_carriers import COMBUSTIBLE

    proof=StratifiedDhwCoverage.model_validate(raw)
    hot=cfg['hot_water']
    kwh_per_litre=4.18*(hot['hot_c']-hot['cold_c'])/3600
    useful_by_zone={z:math.fsum(values['dhw_l'])*kwh_per_litre for z,values in operands.items()
                    if any(values['dhw_l'])}
    provided_zones=(set(useful_by_zone) if proof.allocation_method=='closed_physical_draw' and proof.zone_id is None
                    else set(proof.useful_heat_kwh_by_zone_and_source or {proof.zone_id:None}))
    if set(useful_by_zone)!=provided_zones:
        raise ValueError('Rozdělení pokrytí musí obsahovat právě všechny zásobované zóny.')
    if useful_kwh<=0 or set(equipment)!={proof.primary_source_id,*proof.supplemental_categories}:
        raise ValueError('Vykázané pokrytí vyžaduje kladný odběr a úplnou shodu fyzických zdrojů.')
    book_digest=digest(book)
    if proof.store_result_sha256 is not None and proof.store_result_sha256!=book_digest:
        raise ValueError('Podklad rozdělení pokrytí patří k jiné fyzické bilanci zásobníku.')
    origin=book.get('draw_origin')
    distribution_loss=max(0.,book['totals']['dhw_output_kwh']-useful_kwh)
    if proof.allocation_method=='closed_physical_draw':
        if origin is None or origin['unresolved_stock_kwh']>1e-7:
            raise ValueError('Automatické podíly vyžadují celý fyzicky přiřazený odběr.')
        shares={sid:origin['direct_correction_kwh_by_source'][sid]+origin['exclusive_stock_kwh_by_source'][sid]
                for sid in equipment}
        if len(useful_by_zone)==1 and distribution_loss<=1e-7:
            shares_by_zone={next(iter(useful_by_zone)):shares}
        else:
            shares_by_zone=_physical_dhw_zone_shares(book,operands,useful_by_zone,equipment,kwh_per_litre)
            shares={sid:math.fsum(row[sid] for row in shares_by_zone.values()) for sid in equipment}
        provenance=dict(coverage_origin='closed_physical_draw',coverage_store_result_sha256=book_digest)
    else:
        shares_by_zone=proof.useful_heat_kwh_by_zone_and_source or {proof.zone_id:proof.useful_heat_kwh_by_source}
        shares={sid:math.fsum(row[sid] for row in shares_by_zone.values()) for sid in equipment}
        provenance=dict(coverage_origin='documented_external_useful_heat_allocation',
                        coverage_source_basis=proof.allocation_basis.model_dump(mode='json'))
    for zid,row in shares_by_zone.items():
        _same(math.fsum(row.values()),useful_by_zone[zid],'G.stratified_DHW.coverage_zone.'+zid)
    _same(math.fsum(shares.values()),useful_kwh,'G.stratified_DHW.coverage_total')
    maxima={'local_manual_combustion':.20, 'local_automatic_combustion':.30,
            'other_combined_fixed_row':.70}
    checks={}
    for sid,category in proof.supplemental_categories.items():
        check=dict(supplemental_category=category,
                   supplemental_category_source_basis=proof.source_basis.model_dump(mode='json'))
        if category=='hourly_bivalent_heat_pump':
            if proof.allocation_method!='closed_physical_draw':
                raise ValueError('Bivalentní výjimka vyžaduje fyzicky přiřazený hodinový odběr.')
            check.update(_bivalent_dhw_curve_witness(cfg['stratified_dhw_store'],book,
                                                   proof.primary_source_id,sid))
        elif category=='other_combined_runtime_power':
            store=cfg['stratified_dhw_store']
            heaters=store['layout']['heaters_in_priority_order']
            power=next(h['thermal_power_kw'] for h in heaters if h['physical_source_id']==sid)
            factor=equipment[sid]['generation_factors']['dhw']
            intervals=book['source_carrier_accounting'][sid]['intervals']
            if len(intervals)!=8760:
                raise ValueError('Provozní řádek A.1 vyžaduje úplnou hodinovou řadu doby provozu zdroje.')
            for hour,row in enumerate(intervals,1):
                runtime=_number(row['active_runtime_h'],'G.stratified_DHW.runtime')
                if row['interval']!=hour or not 0<=runtime<=1.+1e-9:
                    raise ValueError('Doba provozu zdroje nemá platnou hodinovou osu.')
                _same(runtime*power,row['carrier_input_kwh']*factor,'G.stratified_DHW.runtime_power_hour')
            runtime=math.fsum(row['active_runtime_h'] for row in intervals)
            generated=runtime*power
            _same(generated,book['source_heat_totals_kwh'][sid],'G.stratified_DHW.runtime_power_year')
            check.update(supplemental_active_runtime_h=runtime,
                         supplemental_operating_thermal_power_kw=power,
                         supplemental_generated_heat_kwh=generated)
        else:
            if category!='other_combined_fixed_row' and equipment[sid]['carrier'] not in COMBUSTIBLE:
                raise ValueError('Spalovací řádek A.1 vyžaduje odpovídající energonositel: '+sid)
            residential=[zid for zid in shares_by_zone if cfg['zones'][zid]['residential']]
            for zid in residential:
                if shares_by_zone[zid][sid]>useful_by_zone[zid]*maxima[category]+1e-7:
                    raise ValueError('Podíl doplňkového zdroje překračuje maximum tabulky A.1: '+sid+' / '+zid)
            if residential:
                check['supplemental_maximum_percent']=100.*maxima[category]
                check['supplemental_limit_zone_ids']=residential
        checks[sid]=check
    opening=_number(book['opening_storage_kwh'],'G.stratified_DHW.opening_storage')
    for sid,value in shares.items():
        if value>book['source_heat_totals_kwh'][sid]+max(0.,opening)+1e-7:
            raise ValueError('Vykázané užitečné teplo překračuje fyzicky dostupné teplo zdroje: '+sid)
        if origin is not None:
            known=origin['direct_correction_kwh_by_source'][sid]+origin['exclusive_stock_kwh_by_source'][sid]
            lower=max(0.,known-distribution_loss)
            upper=known+origin['unresolved_stock_kwh']
            if not lower-1e-7<=value<=upper+1e-7:
                raise ValueError('Rozdělení pokrytí je v rozporu s doloženým původem odebraného tepla: '+sid)
    return {sid:dict(coverage_percent=100.*q/useful_kwh,
                     coverage_percent_by_zone={zid:100.*row[sid]/useful_by_zone[zid]
                                               for zid,row in shares_by_zone.items()},
                     **provenance,**checks.get(sid,{}))
            for sid,q in shares.items()}


def _chp_service_row(chp, row, heatneed, distribution, coverage):
    use=row['service']
    q=chp['CHP_heat_by_service_kwh'][use];fuel=chp['series']['fuel_input_lhv_kwh']
    total=chp['series']['useful_heat_output_kwh']
    thermal_fuel=math.fsum(f*quse/qt if qt else 0. for f,quse,qt in zip(fuel,q,total))
    useful=math.fsum(q)
    return dict(service=use,id=chp['system_id'],carrier=chp['declared_fuel_carrier'],kind='cogeneration',
        nominal_output_kw=row['nominal_output_kw'],generator_input_kwh=thermal_fuel,
        generation_factor=useful/thermal_fuel if thermal_fuel else None,
        distribution_storage_efficiency=distribution,emission_efficiency=row.get('emission_efficiency'),
        useful_need_kwh=heatneed,coverage_percent=coverage,
        generator_input_scope='Physical CHP fuel apportioned over useful heat recipients; same single fuel also produces electricity, not additional statutory delivered energy.')


def _combined_store_inputs(book, equipment, configuration):
    from .penb_stratified_dhw import CombinedStoreInput, _combined_service_accounting

    account=book['combined_source_service_accounting']['sources']
    physical=book['source_carrier_accounting']
    if not equipment or set(account)!=set(physical) or set(account)!=set(equipment):
        raise ValueError('Oddíl G vyžaduje shodu všech fyzických zdrojů společného zásobníku.')
    inputs={}
    for sid,equip in equipment.items():
        allocated, whole=account[sid],physical[sid]
        if allocated['carrier']!=whole['carrier'] or whole['carrier']!=equip['carrier']:
            raise ValueError('Energonositel společného zásobníku neodpovídá zdroji '+sid+'.')
        rows,whole_rows=allocated['intervals'],whole['intervals']
        if len(rows)!=8760 or len(whole_rows)!=8760:
            raise ValueError('Společný zásobník vyžaduje úplné hodinové vstupy obou služeb.')
        fields=('carrier_input_kwh','auxiliary_electricity_kwh')
        heat_pump=equip['kind']=='heat_pump'
        fields+=('environment_kwh','generation_loss_kwh','thermal_output_kwh') if heat_pump else ('active_runtime_h',)
        totals={use:{field:0. for field in fields} for use in ('heating','dhw')}
        for hour,(row,total) in enumerate(zip(rows,whole_rows),1):
            if row['interval']!=hour or total['interval']!=hour or set(row['by_service'])!=set(totals):
                raise ValueError('Rozdělení služeb společného zásobníku má neplatnou časovou osu.')
            for field in fields:
                _same(math.fsum(v[field] for v in row['by_service'].values()),
                      total[field],'G.combined_store.hourly_'+field)
            for use,values in row['by_service'].items():
                if any(values[field]<0 or (values[field]>1e-8 and use not in equip['services'])
                       for field in fields):
                    raise ValueError('Vstup je přiřazen mimo fyzické porty společného zdroje.')
                for field in fields:
                    totals[use][field]+=values[field]
        _same(math.fsum(row['carrier_input_kwh'] for row in totals.values()),
              whole['carrier_input_kwh'],'G.combined_store.annual_carrier')
        if heat_pump:
            _same(math.fsum(row['thermal_output_kwh'] for row in totals.values()),
                  book['source_heat_totals_kwh'][sid],'G.combined_store.annual_heat_at_store_ports')
        inputs[sid]=totals
    specification=CombinedStoreInput.model_validate(configuration)
    try:
        expected=_combined_service_accounting(specification,book)
    except ArithmeticError as error:
        raise ValueError('Oddíl G nemůže z doloženého řízení obnovit bilanci zdrojů zásobníku.') from error
    if digest(expected)!=digest(book['combined_source_service_accounting']):
        raise ValueError('Rozdělení vstupů v oddílu G neodpovídá doloženému řízení a fyzickým portům zásobníku.')
    return inputs


def _documented_combined_dhw_coverage(raw, book, equipment, gross, unresolved, outlet,
                                      useful_kwh, operands, kwh_per_litre):
    from .penb_document import CombinedStoreCoverage

    proof=CombinedStoreCoverage.model_validate(raw)
    if proof.store_result_sha256!=digest(book):
        raise ValueError('Doložené pokrytí TV patří k jinému výpočtu společného zásobníku.')
    rows=proof.useful_heat_kwh_by_zone_and_source
    zones={z:math.fsum(row['dhw_l'])*kwh_per_litre for z,row in operands.items() if any(row['dhw_l'])}
    sources={sid for sid,row in equipment.items() if 'dhw' in row['services']}
    if set(rows)!=set(zones) or any(set(row)!=sources for row in rows.values()):
        raise ValueError('Doložené pokrytí TV musí uvést všechny zásobované zóny a zdroje TV.')
    for zid,row in rows.items():
        _same(math.fsum(row.values()),zones[zid],'G.combined_store.dhw_documented_zone.'+zid)
    shares={sid:math.fsum(row.get(sid,0.) for row in rows.values()) for sid in equipment}
    _same(math.fsum(shares.values()),useful_kwh,'G.combined_store.dhw_documented_total')
    loss=max(0.,outlet-useful_kwh)
    for sid,value in shares.items():
        if not gross[sid]-loss-1e-7<=value<=gross[sid]+unresolved+1e-7:
            raise ValueError('Doložené pokrytí TV odporuje fyzickému odběru zdroje '+sid+'.')
    if unresolved<=1e-8:
        try:
            physical=_physical_dhw_zone_shares(book,operands,zones,equipment,kwh_per_litre)
        except UnresolvedDhwCoverage:
            physical=None
        if physical is not None:
            for zid,row in physical.items():
                for sid,value in row.items():
                    _same(rows[zid].get(sid,0.),value,
                          'G.combined_store.dhw_documented_physical.'+zid+'.'+sid)
    return {sid:dict(coverage_percent=100.*shares[sid]/useful_kwh,
                     coverage_origin='documented_external_useful_heat_allocation',
                     coverage_source_basis=proof.source_basis.model_dump(mode='json'),
                     coverage_store_result_sha256=proof.store_result_sha256) for sid in sources}


def _combined_dhw_coverage(book, equipment, configuration, useful_kwh, operands, kwh_per_litre, documented=None):
    from .penb_stratified_dhw import CombinedStoreInput, draw_origin

    if useful_kwh <= 0:
        return {}
    specification=CombinedStoreInput.model_validate(configuration)
    origin=draw_origin(specification,book['hourly'])
    if digest(origin)!=digest(book['draw_origin']):
        raise ValueError('Původ odběru TV neodpovídá fyzickým krokům společného zásobníku.')
    gross={sid:origin['direct_correction_kwh_by_source'][sid]+origin['exclusive_stock_kwh_by_source'][sid]
           for sid in equipment}
    outlet=book['totals']['dhw_output_kwh']
    _same(math.fsum([*gross.values(),origin['unresolved_stock_kwh']]),outlet,
          'G.combined_store.dhw_outlet')
    if useful_kwh>outlet+1e-7 or book['totals']['dhw_shortfall_kwh']>1e-8:
        raise ValueError('Užitečná potřeba TV musí být plně pokrytá fyzickým výstupem zásobníku.')
    if documented is not None:
        return _documented_combined_dhw_coverage(documented,book,equipment,gross,
            origin['unresolved_stock_kwh'],outlet,useful_kwh,operands,kwh_per_litre)
    if origin['unresolved_stock_kwh']>1e-8:
        return {}
    supplied=[sid for sid,value in gross.items() if value>1e-8]
    if not supplied or any('dhw' not in equipment[sid]['services'] for sid in supplied):
        return {}
    if len(supplied)==1:
        return {sid:dict(coverage_percent=100. if sid==supplied[0] else 0.,
                         coverage_origin='single_source_closed_physical_draw') for sid in equipment}
    if abs(outlet-useful_kwh)<=1e-8:
        return {sid:dict(coverage_percent=100.*value/outlet,
                         coverage_origin='lossless_closed_physical_draw') for sid,value in gross.items()}
    zones={z:math.fsum(row['dhw_l'])*kwh_per_litre for z,row in operands.items() if any(row['dhw_l'])}
    try:
        shares=_physical_dhw_zone_shares(book,operands,zones,equipment,kwh_per_litre)
    except UnresolvedDhwCoverage:
        return {}
    for zid,row in shares.items():
        _same(math.fsum(row.values()),zones[zid],'G.combined_store.dhw_coverage_zone.'+zid)
    useful_by_source={sid:math.fsum(row[sid] for row in shares.values()) for sid in equipment}
    _same(math.fsum(useful_by_source.values()),useful_kwh,'G.combined_store.dhw_useful_coverage')
    return {sid:dict(coverage_percent=100.*value/useful_kwh,
                     coverage_origin='hourly_source_attribution_with_distribution_losses')
            for sid,value in useful_by_source.items()}


def _combined_solar_heating_outlet(systems):
    solar=systems.get('solar_thermal')
    outlet=systems.get('carrier_end_uses_kwh',{}).get('onsite_solar_thermal',{}).get('heating',0.)
    if outlet<=0:
        return None,0.
    if (not solar or not solar['input']['serve_heating'] or solar['input']['serve_dhw']
            or solar['input'].get('method_a_store') is not None):
        raise ValueError('Společný zásobník očekává samostatný solární výstup pro vytápění.')
    _same(outlet,solar['annual']['heating_kwh'],'G.combined_store.solar_heating_outlet')
    _same(outlet,math.fsum(solar['heating_outlet_kwh_by_zone'].values()),'G.combined_store.solar_heating_zones')
    return solar,outlet


def _automatic_combined_heating_coverage(book, equipment, configuration, thermal, systems):
    if thermal['annual_heating_need_kwh']<=0 or systems.get('CHP_annual_physical') or _combined_solar_heating_outlet(systems)[0]:
        return {}
    totals=book['totals']
    if any(totals[key]>1e-8 for key in ('solar_input_kwh','ambient_heat_gain_kwh','heating_shortfall_kwh')):
        return {}
    owners=configuration['initialization']['heater_id_by_layer']
    cold=configuration['layout']['cold_c']
    sources={sid for sid,q in book['source_heat_totals_kwh'].items() if q>1e-8}
    for i,temperature in enumerate(book['initial_layer_temperatures_c'],1):
        if temperature>cold:
            owner=owners.get(str(i))
            if owner not in equipment:
                return {}
            sources.add(owner)
    eligible={sid for sid,item in equipment.items() if 'heating' in item['services']}
    sole_source=next(iter(sources)) if len(sources)==1 else None
    if sole_source not in eligible:
        sole_source=None
    hours=thermal.get('hourly',[])
    physical=book['hourly']
    if len(hours)!=8760 or len(physical)!=8760:
        return {}
    useful=[]
    shares=dict.fromkeys(eligible,0.)
    for i,(hour,row) in enumerate(zip(hours,physical),1):
        need=math.fsum(max(0.,_number(z['power_w'],'G.heating.power_w')) for z in hour['zones'].values())/1000
        output=row['heating_output_kwh']
        if row['interval']!=i or need>output+1e-7:
            raise ValueError('Užitečná potřeba vytápění neodpovídá hodinové dodávce společného zásobníku.')
        useful.append(need)
        if not need:
            continue
        if sole_source is not None:
            shares[sole_source]+=need
            continue
        attributed={}
        for step in row.get('subintervals',(row,)):
            for sid,q in step.get('exclusive_heating_by_source',{}).items():
                attributed[sid]=attributed.get(sid,0.)+q
        if set(attributed)-eligible or abs(math.fsum(attributed.values())-output)>1e-8:
            return {}
        if len(attributed)==1:
            shares[next(iter(attributed))]+=need
        elif abs(need-output)<=1e-8:
            for sid,q in attributed.items():
                shares[sid]+=q
        else:
            return {}
    total=thermal['annual_heating_need_kwh']
    _same(math.fsum(useful),total,'G.combined_store.heating_useful')
    attributed_total=math.fsum(shares.values())
    _same(attributed_total,total,'G.combined_store.heating_source_coverage')
    if attributed_total<=0:
        return {}
    origin='single_source_closed_physical_heating' if sole_source else 'hourly_closed_physical_heating'
    return {sid:dict(coverage_percent=100.*(q/attributed_total),coverage_origin=origin)
            for sid,q in shares.items()}


def _combined_heating_coverage(raw, book, equipment, thermal, systems, zone_ids):
    from .penb_document import CombinedStoreHeatingCoverage

    proof=CombinedStoreHeatingCoverage.model_validate(raw)
    chp=systems.get('CHP_annual_physical')
    if proof.store_result_sha256!=digest(book) or proof.chp_result_sha256!=(digest(chp) if chp else None):
        raise ValueError('Doložené pokrytí vytápění patří k jinému výpočtu zásobníku nebo kogenerace.')
    solar,solar_outlet=_combined_solar_heating_outlet(systems)
    if proof.solar_result_sha256!=(digest(solar) if solar else None):
        raise ValueError('Doložené pokrytí vytápění patří k jinému výpočtu solární termiky.')
    hours=thermal['hourly']
    if len(hours)!=8760 or any(set(row['zones'])!=set(zone_ids) for row in hours):
        raise ValueError('Doložené pokrytí vytápění vyžaduje úplný hodinový výpočet všech zón.')
    needs={z:math.fsum(max(0.,_number(h['zones'][z]['power_w'],'G.heating.power_w')) for h in hours)/1000
           for z in zone_ids}
    needs={z:q for z,q in needs.items() if q>0}
    total=thermal['annual_heating_need_kwh']
    _same(math.fsum(needs.values()),total,'G.combined_store.heating_useful')
    if total<=0:
        raise ValueError('Doložené pokrytí vytápění vyžaduje kladnou užitečnou potřebu.')
    sources={sid for sid,row in equipment.items() if 'heating' in row['services']}
    chp_id=chp['system_id'] if chp and 'heating' in chp['CHP_heat_by_service_kwh'] else None
    rows=proof.useful_heat_kwh_by_zone_and_source
    if solar and ('solar_thermal' in equipment or chp_id=='solar_thermal'):
        raise ValueError('Identifikátor solární termiky nesmí sdílet jiný zdroj.')
    all_sources=sources|({chp_id} if chp_id else set())|({'solar_thermal'} if solar else set())
    if set(rows)!=set(needs) or any(set(row)!=all_sources for row in rows.values()):
        raise ValueError('Doložené pokrytí vytápění musí uvést všechny vytápěné zóny a jejich zdroje.')
    for zid,row in rows.items():
        _same(math.fsum(row.values()),needs[zid],'G.combined_store.heating_documented_zone.'+zid)
    shares={sid:math.fsum(row[sid] for row in rows.values()) for sid in all_sources}
    outlet = book['totals']['heating_output_kwh']
    assigned_store_heat = math.fsum(shares[sid] for sid in sources)
    if assigned_store_heat > outlet+1e-7:
        raise ValueError('Užitečné teplo ze zásobníku překračuje jeho fyzickou dodávku pro vytápění.')
    exclusive = dict.fromkeys(sources, 0.)
    for hour in book['hourly']:
        for step in hour.get('subintervals', (hour,)):
            for sid, heat in step.get('exclusive_heating_by_source', {}).items():
                if sid in exclusive:
                    value = _number(heat, 'G.combined_store.exclusive_heating.'+sid)
                    if value < 0.:
                        raise ValueError('Přiřazený fyzický odběr vytápění musí být nezáporný.')
                    exclusive[sid] += value
    attributed = math.fsum(exclusive.values())
    if attributed > outlet+1e-7:
        raise ValueError('Přiřazený fyzický odběr vytápění převyšuje výstup zásobníku.')
    unresolved = max(0., outlet-attributed)
    outlet_loss = max(0., outlet-assigned_store_heat)
    for sid in sources:
        upper=book['source_heat_totals_kwh'][sid]+book['opening_storage_kwh']
        if shares[sid]>upper+1e-7:
            raise ValueError('Užitečné teplo překračuje fyzicky dostupné teplo zdroje '+sid+'.')
        if not exclusive[sid]-outlet_loss-1e-7 <= shares[sid] <= exclusive[sid]+unresolved+1e-7:
            raise ValueError('Doložené pokrytí vytápění odporuje fyzickému odběru zdroje '+sid+'.')
    if chp_id:
        if shares[chp_id]>math.fsum(chp['CHP_heat_by_service_kwh']['heating'])+1e-7:
            raise ValueError('Užitečné teplo kogenerace překračuje její fyzickou dodávku pro vytápění.')
        for zid,row in rows.items():
            if row[chp_id]>systems['zones'][zid]['CHP_heating_useful_output_kwh']+1e-7:
                raise ValueError('Užitečné teplo kogenerace překračuje fyzickou dodávku do zóny '+zid+'.')
    if solar:
        if shares['solar_thermal']>solar_outlet+1e-7 or any(
                row['solar_thermal']>solar['heating_outlet_kwh_by_zone'][zid]+1e-7
                for zid,row in rows.items()):
            raise ValueError('Užitečné solární teplo překračuje výstup solární termiky pro vytápění.')
    return {sid:dict(coverage_percent=100.*value/total,
                     coverage_origin='documented_external_useful_heat_allocation',
                     coverage_source_basis=proof.source_basis.model_dump(mode='json'),
                     coverage_store_result_sha256=proof.store_result_sha256) for sid,value in shares.items()}


def independent_energy_witness(result):
    """A second, kWh-only traversal of carrier/service/month operands."""
    from .penb_protocol_acceptance import END_USES
    s=result['cases']['actual']['systems'];area=_number(result['energy_reference_area_m2'],'area')
    if area<=0:raise ValueError('Plocha musí být kladná.')
    totals={}
    for field in ('carrier_end_uses_kwh','primary_carrier_end_uses_kwh'):
        matrix=s[field]
        if not isinstance(matrix,dict) or not matrix:raise ValueError('Chybí matice: '+field)
        totals[field]=0.
        for carrier,values in matrix.items():
            if not set(END_USES)<=set(values):raise ValueError('Chybí účel: '+carrier)
            if values.get('auxiliary',0)!=0:raise ValueError('Pomocná energie je započtena podruhé.')
            subtotal=math.fsum(_number(v,field+'.'+carrier+'.'+u) for u,v in values.items())
            totals[field]+=subtotal
            if field=='carrier_end_uses_kwh':_same(subtotal,s['carriers'][carrier],'carrier.'+carrier)
        if field=='carrier_end_uses_kwh':
            for use in END_USES:
                _same(math.fsum(v[use] for v in matrix.values()),s['end_uses'][use],'service.'+use)
    _same(totals['carrier_end_uses_kwh'],s['annual_delivered_kwh'],'annual_delivered')
    _same(totals['primary_carrier_end_uses_kwh'],s['annual_primary_before_export_kwh'],'annual_primary_gross')
    _same(totals['primary_carrier_end_uses_kwh']-s['export_credit_kwh'],s['annual_nonrenewable_primary_kwh'],'annual_primary_net')
    months=s['monthly']
    if len(months)!=12 or [m['month'] for m in months]!=list(range(1,13)):
        raise ValueError('D vyžaduje dvanáct různých měsíců.')
    for carrier,uses in s['carrier_end_uses_kwh'].items():
        for use,value in uses.items():
            _same(math.fsum(m['carrier_end_uses_kwh'][carrier][use] for m in months),value,'months.'+carrier+'.'+use)
    indicators=result['indicators']['actual']
    _same(indicators['delivered']['actual'],s['annual_delivered_kwh']/area,'graphic.delivered')
    _same(indicators['nonrenewable_primary']['actual'],s['annual_nonrenewable_primary_kwh']/area,'graphic.primary')
    for use in END_USES:
        # Residential cooling uses an explicitly different classified scope;
        # its value is checked by the current calculation acceptance, not
        # replaced with the whole-building service ledger here.
        if use=='cooling':continue
        _same(indicators[use]['actual'],s['end_uses'][use]/area,'graphic.'+use)
    from .penb_normative import classify
    for name,row in indicators.items():
        if name not in ('nonrenewable_primary','mean_u','delivered')+END_USES:continue
        if name=='cooling' and row.get('energy_class') is None:
            if not row.get('reason'):raise ValueError('Nezařazené chlazení nemá doložený důvod.')
            continue
        group={'heating':'heating_cooling','cooling':'heating_cooling','dhw':'dhw_humidity',
            'humidity':'dhw_humidity','lighting':'lighting_ventilation','ventilation':'lighting_ventilation'}.get(name,name)
        if row.get('energy_class')!=classify(group,row['actual'],row['reference'])['energy_class']:
            raise ValueError('Grafická třída neodpovídá aktuálním číslům: '+name)
    return dict(delivered_kwh=s['annual_delivered_kwh'],primary_gross_kwh=s['annual_primary_before_export_kwh'],
        primary_net_kwh=s['annual_nonrenewable_primary_kwh'],area_m2=area,months=12,
        units='source kWh; annual presentation MWh; specific presentation kWh/(m2 year)',
        arithmetic_only=True,calculation_methods_accepted=False)


def measures_report(result, cfg, alternatives):
    """§8 effects from one combined case; statutory double-A exemption."""
    from .penb_normative import classify
    indicators=result['indicators']['actual'];classes={}
    for key in ('delivered','nonrenewable_primary'):
        row=indicators[key]
        classes[key]=classify(key,row['actual'],row['reference'])['energy_class']
        if row['energy_class']!=classes[key]:raise ValueError('Třída neodpovídá aktuálnímu ukazateli: '+key)
    if all(value=='A' for value in classes.values()):
        return dict(required=False,reason='406/2000 §7a(4)(e): třída A u dodané i neobnovitelné primární energie.',
            classes=classes,combined_case_key=None,calculation_methods_accepted=False)
    from .penb_document import RecommendedPackage
    raw=(result.get('document_context') or {}).get('recommended_package') or (cfg.get('document_data') or {}).get('recommended_package')
    if raw is None:raise ValueError('Doložte soubor doporučených opatření a jeho společný přepočet podle §8.')
    package=RecommendedPackage.model_validate(raw)
    chosen=result['cases'][package.combined_case_key];thermal=chosen['thermal'];systems=chosen['systems']
    if thermal.get('input_sha256')!=package.combined_case_input_sha256:
        raise ValueError('Soubor opatření není svázán s vlastním společným tepelným přepočtem.')
    actual=result['cases']['actual'];area=result['energy_reference_area_m2']
    ref=indicators['nonrenewable_primary']['reference']
    after=classify('nonrenewable_primary',systems['annual_nonrenewable_primary_kwh']/area,ref)['energy_class']
    from .penb_requirements import reference_contract
    before=classes['nonrenewable_primary'];new=reference_contract(cfg.get('requirement_route'))['evaluation']=='new_building'
    target='A' if new else 'C' if before in 'DEFG' else chr(max(65,ord(before)-1))
    if after>target:raise ValueError('Soubor opatření nedosáhl cílové třídy '+target+' podle §8(2).')
    feasible={row['id'] for row in alternatives if row.get('all_feasible') is True}
    selected=set(package.included_alternative_ids)
    if selected-{r['id'] for r in alternatives}:raise ValueError('Opatření odkazují na neexistující alternativní systém.')
    if feasible and not selected.intersection(feasible):
        raise ValueError('Vhodný soubor neobsahuje ani jednu proveditelnou alternativu podle §8(1).')
    savings=dict(heating_need_kwh=actual['thermal']['annual_heating_need_kwh']-thermal['annual_heating_need_kwh'],
        delivered_kwh=actual['systems']['annual_delivered_kwh']-systems['annual_delivered_kwh'],
        nonrenewable_primary_kwh=actual['systems']['annual_nonrenewable_primary_kwh']-systems['annual_nonrenewable_primary_kwh'])
    for key,value in savings.items():_number(value,'combined_savings.'+key)
    return dict(required=True,combined_case_key=package.combined_case_key,combined_case_input_sha256=thermal['input_sha256'],
        target_class=target,result_class=after,before_class=before,savings=savings,
        package=package.model_dump(mode='json'),synergy_from_single_combined_calculation=True,
        requires_selected_case_method_acceptance=True,calculation_methods_accepted=False)


def lighting_reporting_factors(result,cfg,zid):
    """Source-bound reporting aggregation, not a second annual solver.

    FD is weighted by FO as well as baseline power, so the aggregate product
    preserves their correlation. The statutory template does not prescribe a
    unique averaging rule; this definition is printed with the table.
    """
    from .penb_assessment_models import ZoneUse
    from .penb_declared_profiles import resolve
    from .penb_climate import hourly
    from .penb_lighting import occupancy_factor,reference_parameters
    use=ZoneUse.model_validate(cfg['zones'][zid]);spec=use.lighting_hourly
    if use.lighting_regions is not None:
        from .penb_lighting_regions import reporting_factors
        port=result.get('document_operands')or {}
        if port.get('configuration_sha256')!=digest(cfg)or port.get('payload_sha256')!=digest(port.get('zones')):
            raise ValueError('Lighting-region report requires the current original source service operands.')
        return reporting_factors(use,port['zones'][zid])
    if spec is None:
        return dict(Fsource=use.lighting_source_factor,FO=1.,FD=use.lighting_daylight_factor,FC=1.,
            aggregation='Použitá konstantní větev výpočtu; samostatné řízení přítomností a konstantní osvětleností se nepoužije.')
    profile=resolve(use);weather=hourly();rows=[]
    use_reference_lighting=use.reference_lighting_source() is not None
    p=reference_parameters(spec.parameters,use.residential) if use_reference_lighting else spec.parameters
    daylight=spec.reference_daylight_factors if use_reference_lighting else spec.daylight_factors
    for n,(h,w) in enumerate(zip(profile['hours'],weather)):
        if (h['month'],h['day'],h['hour_ending'])!=(w['month'],w['day'],w['hour_end']):
            raise ValueError('Kalendář osvětlení neodpovídá použitým profilům a klimatu.')
        required=(h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0)
        density=h['occupancy_m2_person'];design=profile['design_occupancy_m2_unit']
        absence=spec.constant_absence_factor if spec.absence_method=='constant' else max(0.,min(1.,1-design/density)) if density and density>0 else 1.
        fo=occupancy_factor(absence,p.occupancy_control_factor,p.occupancy_dependency)
        if p.daylight_method=='declared_factors':
            q=daylight.hours[n]
            if (q.month,q.day,q.hour_ending)!=(h['month'],h['day'],h['hour_ending']):raise ValueError('Řada denního světla má jiný kalendář.')
            _same(q.required_illuminance_lx,required,'lighting.required_lux')
            fd=q.daylight_time_fraction*(1-q.daylight_supply_factor*q.daylight_control_factor)+q.night_time_fraction
        else:
            shade=spec.shading_multiplier[n] if isinstance(spec.shading_multiplier,list) else spec.shading_multiplier
            indoor=w['illuminance_lx']*spec.unshaded_daylight_factor_percent/100*shade
            fd=max(0.,1-indoor/required) if required else 0.
        rows.append((required,fo,fd))
    receipt=next((x for x in result.get('verification_scope',{}).get('lighting_acceptance',{}).get('zones',[]) if x['zone_id']==zid),None)
    if receipt is None or receipt.get('actual_FO_FD_sha256')!=digest([[fo,fd] for _,fo,fd in rows]):
        raise ValueError('Vykazovací FO/FD neodpovídají nezávisle přezkoumané skutečné hodinové řadě.')
    base=math.fsum(v for v,fo,fd in rows);occupied=math.fsum(v*fo for v,fo,fd in rows)
    if base<=0 or occupied<=0:raise ValueError('Kladné osvětlení nemá definovaný základ vážení činitelů.')
    return dict(Fsource=p.light_source_factor,FO=occupied/base,FD=math.fsum(v*fo*fd for v,fo,fd in rows)/occupied,
        FC=p.constant_illuminance_factor,maintenance_correction=.8/p.maintenance_factor,
        aggregation='Činitele vážené základním příkonem; FD navíc vážený FO, aby součin zachoval společný účinek. Samostatná údržbová korekce není FD.')


def _selected_dhw_heat_port_reporting(cfg,systems):
    """Only the reviewed single aggregate shared-gas + periodic MethodB route."""
    hot=cfg.get('hot_water') or {};supply=cfg.get('shared_heating_dhw_supply') or {}
    pre=(cfg.get('pv') or {}).get('thermal_preheater') or {};sources=supply.get('sources') or []
    return (hot.get('enabled') is True and hot.get('pipe_loss_operation')=='continuous'
        and cfg.get('dhw_distribution') is None and pre.get('state_boundary')=='periodic_temperature'
        and systems.get('photovoltaic_thermal_store') is not None and len(sources)==1
        and sources[0].get('kind')=='boiler' and sources[0].get('carrier')=='gas'
        and sources[0].get('performance_basis')=='net_calorific_value'
        and sources[0].get('boiler') is None and sources[0].get('seasonal_heat_pump') is None)


def _current_dhw_heat_port_reporting(cfg,actual,port,declared):
    """Current heat-only document readout; neither a source fact nor norm eta."""
    from pathlib import Path
    from . import penb_dhw_reporting_heat_ports as heat_ports
    if hashlib.sha256(Path(heat_ports.__file__).read_bytes()).hexdigest()!='6ceee16cef9ba40af38c80e14116762c011b87e5be0becb4b6f78bf053acb117':
        raise ValueError('Neověřená zdrojová funkce vykazování tepelné hranice TV.')
    report=heat_ports.readout(cfg,actual,port,convention='generator_thermal_outlet_net_exchange')
    if declared:_same(declared['value'],report['selected_value'],'G.current_DHW_reporting_boundary')
    boundary=deepcopy(report);ports=report['heat_ports'];summary=report['common_need_summary']
    boundary.update(system_id=summary['system_id'],declared_reporting_convention=report['selected_convention'],
        dimensionless_value=report['selected_value'],
        source_legal_locator='Vyhláška264/2020 Sb., aktuální příloha4 G: potřeba TV, účinnosti a pokrytí; uvedená NET tepelná hranice je transparentní vykazovací konvence, nikoli jedinečný normový vzorec.',
        heat_port_numerator_kwh=ports['useful_actual_tap_heat_kwh'],
        heat_port_denominator_kwh=ports['shared_generator_TV_heat_outlet_kwh']+ports['immersion_heat_to_preheater_kwh'],
        signed_room_heat_transfer_kwh=ports['preheater_signed_room_loss_kwh'],
        periodic_enthalpy_change_kwh=ports['periodic_enthalpy_change_kwh'])
    return boundary


def formal_data(result,cfg,presentation):
    """Current Annex4 inventory from calculated operands and sourced facts.

    This does not accept methods. In the pipeline the service vectors are
    separately rebound to the freshly compiled source before this is used.
    """
    data={};missing=[]
    def attempt(section,path,fn):
        try:return fn()
        except (KeyError,TypeError,ValueError,AttributeError,IndexError,StopIteration) as e:
            missing.append(dict(section=section,path=path,reason=str(e) or 'Chybí vykazovací podklad.'));return None
    metadata=presentation.get('metadata') or {};area=result.get('energy_reference_area_m2');actual=result.get('cases',{}).get('actual',{});s=actual.get('systems',{})
    facts=metadata.get('template_facts') or {}
    def geometry():
        from . import penb_report_design_conditions
        g=result['protocol']['geometry'];rows=[]
        _same(g['external_conditioned_volume_m3'],metadata['external_conditioned_volume_m3'],'A.volume')
        if result.get('mixed_boundary_area_error'):
            raise ValueError(result['mixed_boundary_area_error'])
        if 'mixed_boundary_area' in result:
            from .penb_mixed_boundary_area import reporting_area
            inventory = result['mixed_boundary_area']
            for kind, value in inventory['source_m2'].items():
                _same(value, inventory['thermal_elements_m2'][kind], 'A.surface_area.' + kind)
            expected_area = reporting_area(inventory, 'thermal_elements_m2')
        else:
            expected_area = math.fsum(e['area_m2'] for e in result['envelope_elements'])
        _same(g['envelope_area_m2'], expected_area, 'A.envelope_area')
        _same(g['envelope_to_volume_m_inv'],g['envelope_area_m2']/g['external_conditioned_volume_m3'],'A.shape')
        temperatures=penb_report_design_conditions.temperatures(result,cfg)
        for zid,use in cfg['zones'].items():
            z=next(z for z in result['zones'] if z['zone_id']==zid)
            if not z.get('conditioned',True) and metadata['zone_reference_areas_m2'][zid]==0:continue
            profile_basis=z.get('profile_basis')
            statutory=(profile_basis or {}).get('statutory_use',{})
            design_temperature=temperatures[zid] if zid in temperatures else statutory['design_heating_temperature_c']
            rows.append(dict(id=zid,name=z['name'],profile=use['profile_id'],heating=use['heating_enabled'],cooling=use['cooling_enabled'],
                design_temperature_c=design_temperature,area_m2=metadata['zone_reference_areas_m2'][zid],
                **(dict(future_fitout=z['future_fitout']) if 'future_fitout' in z else {}),
                **(dict(profile_basis=profile_basis,annual_technical_sensible_gain_kwh=z.get('annual_technical_sensible_gain_kwh')) if profile_basis else {})))
        declared=facts.get('translucent_vertical_share_percent')
        elements=result['envelope_elements'];openings=[e for e in elements if e.get('construction_kind',e.get('construction')) in ('window','door')]
        assembly = any('curtain_wall' in e or 'projected_skylight' in e for e in elements)
        unknown_door = any(e.get('construction_kind',e.get('construction')) == 'door' and 'curtain_wall' not in e
                           for e in openings)
        mixed_boundary = any(e.get('boundary') != 'Outdoors' for e in elements if 60<=e.get('tilt_deg',-1)<=120)
        if declared:ratio=declared['value'];basis='Doložený podíl: '+declared['source_basis']['locator']
        elif assembly and not unknown_door and not mixed_boundary and cfg.get('reference_selection_policy') == 'source_checked_geometry':
            # A uses the same external vertical geometry as the assembly
            # reference. It is the translucent construction area, including
            # its frame, rather than net glass used for the solar ledger.
            facade = result['reference_calculations']['classification']['audit']['facade_area_ratio']
            if facade.get('exact_source_geometry_used') is not True:
                raise ValueError('Chybí podíl průsvitné části z ověřené zdrojové geometrie pláště.')
            total = _number(facade['vertical_facade_area_m2'], 'A.vertical_facade_area')
            translucent = _number(facade['vertical_glazing_area_m2'], 'A.vertical_translucent_area')
            if not 0 <= translucent <= total or total <= 0:
                raise ValueError('Plochy průsvitné části a celé svislé fasády nejsou konzistentní.')
            share = translucent / total
            _same(facade['glazing_to_facade_ratio'], share, 'A.vertical_translucent_share')
            ratio = 100 * share
            basis = 'Z přesných ploch a sklonů obálky. Průsvitná část zahrnuje příslušný rám.'
        elif (result.get('mixed_boundary_area') or {}).get('vertical_construction_areas_m2'):
            areas = result['mixed_boundary_area']['vertical_construction_areas_m2']
            constructions = cfg['constructions']
            total = math.fsum(areas.values())
            glazed = math.fsum(area for key, area in areas.items()
                if constructions[key]['kind'] == 'window' or
                (constructions[key]['kind'] == 'door' and (constructions[key].get('glazing_optics') or {}).get('glazing_fraction', 0) > 0))
            ratio = 100 * glazed / total
            basis = 'Pracovní odhad z ploch modelu včetně rámů. Dveře bez uvedené prosklené části jsou považovány za neprůsvitné.'
            missing.append(dict(section='A', path='estimated_translucent_vertical_share',
                reason='Podíl průsvitných svislých konstrukcí vychází z modelu a předpokladu o výplních dveří.'))
        elif not openings:ratio=0.;basis='Modelovaná obálka neobsahuje žádné okenní ani dveřní průsvitné konstrukce.'
        elif mixed_boundary or any(e.get('construction_kind',e.get('construction'))=='door' for e in openings):
            raise ValueError('Doložte podíl průsvitných konstrukcí ve svislé obálce; dveře nebo sousední/zemní svislé plochy nelze zaměnit za podíl skla v rámu.')
        else:
            vertical=[e for e in elements if 60<=e.get('tilt_deg',-1)<=120]
            denom=math.fsum(e['area_m2'] for e in vertical)
            if denom<=0:raise ValueError('Chybí plocha svislé obálky pro podíl průsvitných konstrukcí.')
            ratio=100*math.fsum(e['area_m2'] for e in vertical if e.get('construction_kind',e.get('construction'))=='window')/denom
            basis='Odvozeno z celých okenních konstrukcí a celé svislé venkovní obálky; střešní okna nejsou svislou obálkou.'
        return dict(envelope_area_m2=g['envelope_area_m2'],shape_m_inv=g['envelope_to_volume_m_inv'],
            volume_m3=g['external_conditioned_volume_m3'],area_m2=area,translucent_vertical_share_percent=ratio,ratio_basis=basis,zones=rows)
    data['A']=attempt('A','protocol.geometry/zones/vertical_translucent_share',geometry)
    port=result.get('document_operands')
    def service_operands():
        if port is None:raise ValueError('Chybí přesné původní hodinové průtoky, litry TV a osvětlení použité výpočtem.')
        if port['version']!='current-service-document-operands-v1' or port['configuration_sha256']!=digest(cfg) or port['payload_sha256']!=digest(port['zones']):raise ValueError('Dokumentové operandové řady mají jiný otisk konfigurace nebo obsahu.')
        if port.get('hot_water')!={k:cfg['hot_water'][k] for k in ('enabled','hot_c','cold_c')}:raise ValueError('Dokumentový odběr vody má jiné skutečně použité teploty nebo stav služby.')
        if set(port['zones'])!=set(cfg['zones']):raise ValueError('Dokumentové operandové řady mají jiné zóny.')
        for zid,row in port['zones'].items():
            for key in ('mechanical_flow_m3_h','dhw_l','lighting_kwh'):
                values=row[key]
                if len(values)!=8760 or any(type(v) not in (float,int) or not math.isfinite(v) or v<0 for v in values):raise ValueError('Neúplná hodinová řada '+zid+'.'+key)
        lighting_kwh=math.fsum(math.fsum(row['lighting_kwh']) for row in port['zones'].values())
        battery_booking=s.get('photovoltaic_battery_subsystem')
        if battery_booking is not None:
            book=battery_booking['calculation']
            _same(lighting_kwh,book['terminal_annual']['end_uses_kwh']['lighting'],'document.lighting_terminal')
            # The delivered-energy ledger also assigns part of the upstream
            # storage loss to lighting. The fixtures do not consume that loss.
            lighting_kwh+=book['annual_battery_loss_by_slot_kwh']['lighting']
        _same(lighting_kwh,s['end_uses']['lighting'],'document.lighting')
        return port['zones']
    operands=attempt('G','document_operands',service_operands)
    data['G']=dict(ventilation=[],lighting=[],services=[],dhw_volume_m3=None,dhw_useful_kwh=None)
    def service_rows():
        from .penb_future_fitout import raw_reference
        rows=[];technical=presentation['systems'];hot=cfg['hot_water'];dhw_useful=0.;volume=0.;dhw_systems={};combined_inputs=None
        future_water={zid:row['dhw'] for zid,row in s.get('fitout_heat_water_by_zone',{}).items() if 'dhw' in row}
        if hot['enabled'] or future_water:
            if operands is None:raise ValueError('Chybí skutečná řada odběru TV.')
        if hot['enabled']:
            volume=math.fsum(math.fsum(v['dhw_l']) for zid,v in operands.items() if zid not in future_water)/1000
            dhw_useful=volume*1000*4.18*(hot['hot_c']-hot['cold_c'])/3600
        for zid,entry in future_water.items():
            design=raw_reference(cfg['zones'][zid],'dhw')['dhw_design']
            litres=math.fsum(operands[zid]['dhw_l'])
            _same(litres,entry['draw_l'],'G.fitout_dhw.'+zid+'.volume')
            _same(litres*4.18*(design['hot_c']-design['cold_c'])/3600,entry['useful_need_kwh'],
                  'G.fitout_dhw.'+zid+'.useful_need')
        fitout_dhw_need=math.fsum(entry['useful_need_kwh'] for entry in future_water.values())
        for row in technical['services']:
            if not row['present']:continue
            use=row['service']
            # Ventilation, humidity and lighting have their own G tables.
            # They must never fall through the room-cooling source mapping.
            if use not in {'heating','dhw','cooling'}:continue
            if use in {'heating','dhw'} and cfg.get('combined_stratified_store') is not None:
                equipment={e['source_id']:e for e in technical['equipment_sources']
                           if e['branch']=='combined_stratified_store'}
                if combined_inputs is None:
                    combined_inputs=_combined_store_inputs(s['combined_stratified_store'],equipment,
                        cfg['combined_stratified_store'])
                fact_key=('combined_store_heating_distribution_storage_efficiency' if use=='heating'
                          else 'dhw_distribution_storage_efficiency')
                fact=facts.get(fact_key)
                if fact is None:
                    missing.append(dict(section='G',path='template_facts.'+fact_key,
                        reason='Doložte roční účinnost rozvodu a akumulace společného zásobníku pro tuto službu.'))
                heatneed=actual['thermal']['annual_heating_need_kwh'] if use=='heating' else dhw_useful
                coverage=(_combined_dhw_coverage(s['combined_stratified_store'],equipment,
                    cfg['combined_stratified_store'],dhw_useful,operands,
                    4.18*(hot['hot_c']-hot['cold_c'])/3600,
                    facts.get('combined_store_dhw_coverage')) if use=='dhw' else {})
                if use=='heating':
                    coverage=_automatic_combined_heating_coverage(s['combined_stratified_store'],equipment,
                        cfg['combined_stratified_store'],actual['thermal'],s)
                    declared=facts.get('combined_store_heating_coverage')
                    if declared is not None:
                        documented=_combined_heating_coverage(declared,s['combined_stratified_store'],equipment,
                            actual['thermal'],s,cfg['zones'])
                        for sid,automatic in coverage.items():
                            _same(documented[sid]['coverage_percent'],automatic['coverage_percent'],
                                  'G.combined_store.heating_documented_physical.'+sid)
                        coverage=documented
                if use=='heating' and heatneed>0 and not coverage:
                    missing.append(dict(section='G',path='combined_stratified_store.heating_coverage',
                        reason='Doložte rozdělení užitečného vytápění mezi zdroje společné soustavy.'))
                if use=='dhw' and dhw_useful>0 and not coverage:
                    missing.append(dict(section='G',path='combined_stratified_store.dhw_coverage',
                        reason='Doložte rozdělení užitečného odběru TV mezi zdroje společné zásoby a případné ztráty rozvodu.'))
                chp=s.get('CHP_annual_physical')
                if chp is not None and use in chp['CHP_heat_by_service_kwh']:
                    rows.append(_chp_service_row(chp,row,heatneed,row.get('distribution_efficiency'),None)
                        | coverage.get(chp['system_id'],{}))
                if use=='heating':
                    solar,solar_outlet=_combined_solar_heating_outlet(s)
                    if solar:
                        rows.append(dict(service=use,id='solar_thermal',carrier='onsite_solar_thermal',
                            kind='solar_thermal',nominal_output_kw=None,generator_input_kwh=solar_outlet,
                            generation_factor=None,distribution_storage_efficiency=None,emission_efficiency=None,
                            useful_need_kwh=heatneed,**coverage.get('solar_thermal',dict(coverage_percent=None)),
                            generator_input_scope='Výstup samostatného solárního zásobníku do vytápění.'))
                for sid,equip in equipment.items():
                    if use not in equip['services']:
                        continue
                    input_row=combined_inputs[sid][use]
                    carrier_input=input_row['carrier_input_kwh']
                    factor=equip['generation_factors'][use]
                    if equip['kind']=='heat_pump':
                        factor=input_row['thermal_output_kwh']/carrier_input if carrier_input else None
                    rows.append(dict(service=use,id=sid,carrier=equip['carrier'],kind=equip['kind'],
                        nominal_output_kw=equip['nominal_output_kw'],generator_input_kwh=carrier_input,
                        generation_factor=factor,
                        distribution_storage_efficiency=fact['value'] if fact else None,
                        emission_efficiency=row.get('emission_efficiency'),useful_need_kwh=heatneed,
                        **coverage.get(sid,dict(coverage_percent=None)),
                        system_id=cfg['combined_stratified_store']['layout']['store']['physical_store_id'],
                        generator_input_scope='Vstup fyzického zdroje podle řízení nabíjení a přímého dohřevu TV.'))
                continue
            if use=='dhw' and (s.get('solar_thermal',{}).get('input',{}).get('method_a_store') is not None):
                from . import penb_solar_reporting
                boundary=penb_solar_reporting.shared_dhw(cfg,actual,port,technical['equipment_sources'],
                    facts.get('dhw_distribution_storage_efficiency'))
                boundaries=[boundary]
                if s['solar_thermal']['input'].get('project_connections') is not None:
                    connected=set(boundary['common_need_summary']['zone_ids'])
                    boundaries.extend(penb_solar_reporting.independent_dhw_sections(
                        cfg,actual,port,technical['equipment_sources'],connected))
                    _same(math.fsum(row['common_need_summary']['actual_DHW_volume_m3'] for row in boundaries),
                          volume+math.fsum(row['draw_l'] for row in future_water.values())/1000,'G.DHW.partitioned_volume')
                    _same(math.fsum(row['common_need_summary']['useful_need_heat_kwh'] for row in boundaries),
                          dhw_useful+fitout_dhw_need,'G.DHW.partitioned_useful')
                for item in boundaries:
                    if item['system_id'] in dhw_systems:raise ValueError('Duplicitní fyzická soustava TV.')
                    dhw_systems[item['system_id']]=item
                continue
            if use=='dhw' and (hot.get('shared_detailed_scope') or
                    hot.get('independent_scope') and s.get('solar_thermal') is None):
                from . import penb_solar_reporting
                boundaries=penb_solar_reporting.independent_dhw_sections(cfg,actual,port,technical['equipment_sources'],set())
                _same(math.fsum(item['common_need_summary']['useful_need_heat_kwh'] for item in boundaries),
                      dhw_useful+fitout_dhw_need,'G.DHW.independent_useful')
                _same(math.fsum(item['common_need_summary']['actual_DHW_volume_m3'] for item in boundaries),
                      volume+math.fsum(row['draw_l'] for row in future_water.values())/1000,'G.DHW.partitioned_volume')
                for item in boundaries:
                    if item['system_id'] in dhw_systems:raise ValueError('Duplicitní fyzická soustava TV.')
                    dhw_systems[item['system_id']]=item
                continue
            if use=='dhw' and cfg.get('stratified_dhw_store') is not None:
                book=s.get('stratified_dhw_store')
                equipment={e['source_id']:e for e in technical['equipment_sources']
                           if e['branch']=='stratified_dhw_store'}
                carrier_book=(book or {}).get('source_carrier_accounting',{})
                if not equipment or set(equipment)!=set(carrier_book):
                    raise ValueError('Oddíl G vyžaduje fyzickou knihu všech zdrojů vrstveného zásobníku TV.')
                declared=facts.get('dhw_distribution_storage_efficiency')
                if declared is None:
                    raise ValueError('Pro vrstvený zásobník TV doložte roční vykazovací účinnost distribuce a akumulace.')
                coverage_source=None
                totals=book.get('totals',{})
                coverage_facts=facts.get('stratified_dhw_coverage')
                single_source=len(equipment)==1 and dhw_useful>0 and bool(totals)
                if single_source or coverage_facts is not None:
                    network=(s.get('dhw_distribution') or {}).get('annual_flows_kwh',{})
                    expected=dhw_useful+(network['stub_loss_kwh'] if network else
                        s['dhw_aggregate_loss_audit']['annual_pipe_loss_kwh'])
                    _same(totals['dhw_output_kwh'],expected,'G.stratified_DHW.draw_port')
                    if coverage_facts is not None and totals['dhw_shortfall_kwh']>1e-8:
                        raise ValueError('Rozdělení pokrytí vyžaduje plně obsloužený odběr TV.')
                if single_source:
                    sid=next(iter(equipment))
                    if (totals['dhw_shortfall_kwh']<=1e-8
                            and totals['ambient_heat_gain_kwh']<=1e-8 and totals['solar_input_kwh']==0
                            and network.get('auxiliary_to_water_kwh',0.)<=1e-8
                            and book['source_heat_totals_kwh'][sid]>0):
                        coverage_source=sid
                documented=(_declared_stratified_dhw_coverage(coverage_facts,cfg,operands,book,equipment,dhw_useful)
                    if coverage_facts is not None else {})
                for sid,equip in equipment.items():
                    physical=carrier_book[sid]
                    if physical['carrier']!=equip['carrier']:
                        raise ValueError('Energonositel zdroje vrstveného zásobníku nesouhlasí s konfigurací: '+sid)
                    factor=equip['generation_factors'][use]
                    if equip['kind']=='heat_pump':
                        heat=math.fsum(r['thermal_output_kwh'] for r in physical['intervals'])
                        _same(heat,book['source_heat_totals_kwh'][sid],'G.stratified_DHW.'+sid+'.heat_at_store_ports')
                        factor=heat/physical['carrier_input_kwh'] if physical['carrier_input_kwh'] else None
                    else:
                        _same(physical['carrier_input_kwh']*factor,book['source_heat_totals_kwh'][sid],
                              'G.stratified_DHW.'+sid+'.heat_at_store_ports')
                    rows.append(dict(service=use,id=sid,carrier=equip['carrier'],kind=equip['kind'],
                        nominal_output_kw=equip['nominal_output_kw'],generator_input_kwh=physical['carrier_input_kwh'],
                        generation_factor=factor,distribution_storage_efficiency=declared['value'],
                        emission_efficiency=row.get('emission_efficiency'),useful_need_kwh=dhw_useful,
                        **documented.get(sid,dict(coverage_percent=100. if sid==coverage_source else None,
                            coverage_origin='single_source_closed_draw_without_external_heat' if sid==coverage_source else None)),
                        generator_input_scope='Vstup skutečného zdroje do bilance zásobníku před alokací FVE.'))
                continue
            if use=='dhw' and _selected_dhw_heat_port_reporting(cfg,s):
                boundary=_current_dhw_heat_port_reporting(cfg,actual,port,facts.get('dhw_distribution_storage_efficiency'))
                if boundary['system_id'] in dhw_systems:raise ValueError('Duplicitní společná soustava TV.')
                dhw_systems[boundary['system_id']]=boundary
                continue
            dispatch=s.get('heating_source_dispatch' if use=='heating' else 'dhw_source_dispatch' if use=='dhw' else 'cooling_source_dispatch')
            sources=(dispatch or {}).get('sources',[])
            if (use in {'heating', 'dhw'} and s.get('fitout_shared_ahu_heating_plant') is not None
                    and s.get('shared_heating_dhw_dispatch') is not None):
                members = {entry['source_id'] for entry in technical['equipment_sources'] if use in entry['services']}
                for source in sources:
                    if source['id'] not in members:
                        for quantity in ('useful_output_kwh', 'carrier_input_kwh', 'auxiliary_kwh'):
                            _same(source[quantity], 0., 'G.shared_ahu_heating.unconnected_service.' + use + '.' + quantity)
                sources = [source for source in sources if source['id'] in members]
            heatneed=actual['thermal']['annual_heating_need_kwh'] if use=='heating' else dhw_useful if use=='dhw' else actual['thermal']['annual_cooling_need_kwh']
            distribution=row.get('distribution_efficiency')
            replacement_thermal=row.get('fitout_thermal_by_zone',{})
            shared_heat=row.get('fitout_shared_ahu_heating_plant') if use=='heating' else None
            local_heat=row.get('fitout_local_supplemental_heating',{})
            local_useful=math.fsum(device['useful_need_kwh'] for devices in local_heat.values() for device in devices.values())
            local_fuel=math.fsum(device['generator_input_kwh'] for devices in local_heat.values() for device in devices.values())
            if shared_heat is not None:
                heatneed+=shared_heat['coil_useful_heating_kwh']
                _same(heatneed, shared_heat['useful_heating_kwh'] + local_useful + math.fsum(
                    entry['useful_need_kwh'] for entry in replacement_thermal.values()), 'G.shared_ahu_heating.useful_need')
                _same(math.fsum(z['heating_generator_input_kwh'] for z in s['zones'].values()),
                    shared_heat['generator_input_kwh'] + local_fuel + math.fsum(
                        entry['generator_input_kwh'] for entry in replacement_thermal.values()), 'G.shared_ahu_heating.generator_input')
            total_need=heatneed+fitout_dhw_need if use=='dhw' else heatneed
            ordinary_coverage=100.
            if local_heat:
                heatneed=max(0.,heatneed-local_useful)
                ordinary_coverage=100*heatneed/total_need if total_need else 0.
                for zid, devices in local_heat.items():
                    for sid, entry in devices.items():
                        hydronic='water_exchanger_basis' in entry
                        rows.append(dict(service=use,id=sid,zone_id=zid,carrier=entry['carrier'],
                            kind='local_hydronic_stove' if hydronic else 'local_room_heater',
                            nominal_output_kw=entry['nominal_output_kw'],generator_input_kwh=entry['generator_input_kwh'],
                            generation_factor=entry['generation_efficiency'],
                            distribution_storage_efficiency=entry.get('distribution_efficiency',1.),
                            emission_efficiency=entry.get('emission_efficiency',1.),useful_need_kwh=entry['useful_need_kwh'],
                            coverage_percent=100*entry['useful_need_kwh']/total_need if total_need else 0.,
                            coverage_origin=('CSN730331-1-A1-local-stove-with-water-exchanger' if hydronic
                                else 'CSN730331-1-A1-seasonal-local-direct-heat')))
            if replacement_thermal:
                if use=='heating':
                    heatneed-=math.fsum(entry['useful_need_kwh'] for entry in replacement_thermal.values())
                    if heatneed < -1e-8:
                        raise ValueError('Užitečné teplo budoucích soustav přesahuje vypočtenou potřebu budovy.')
                    heatneed=max(0.,heatneed)
                ordinary_coverage=100*heatneed/total_need if total_need else 0.
                for zid,entry in replacement_thermal.items():
                    status=raw_reference(cfg['zones'][zid],use)
                    if entry['carrier']!=status[use+'_design']['carrier'] or entry['source_basis']!=status['source_basis']:
                        raise ValueError('Energonositel nebo původ budoucí soustavy neodpovídá zadání.')
                    if shared_heat is None:
                        _same(s['zones'][zid][use+'_generator_input_kwh'],entry['generator_input_kwh'],
                              'G.fitout_'+use+'.'+zid+'.generator_input')
                    solar_output=entry.get('solar_covered_kwh',0.)
                    useful=entry['useful_need_kwh']
                    backup_distribution=entry['distribution_efficiency']
                    if 'solar_covered_kwh' in entry:
                        solar_useful=solar_output
                        if use=='heating':
                            solar_useful*=entry['distribution_efficiency']*entry['emission_efficiency']
                        if solar_useful>useful+1e-8:
                            raise ValueError(f'{zid}: solární pokrytí v části G překračuje užitečnou potřebu.')
                        useful=max(0.,useful-solar_useful)
                        if use=='dhw':
                            backup_output=entry['external_backup_output_kwh']
                            backup_distribution=useful/backup_output if backup_output else None
                        rows.append(dict(service=use,id='solar_thermal:'+zid,carrier='onsite_solar_thermal',
                            kind='solar_thermal',nominal_output_kw=None,generator_input_kwh=solar_output,
                            generation_factor=1.,distribution_storage_efficiency=entry['distribution_efficiency'] if use=='heating' else 1.,
                            emission_efficiency=entry['emission_efficiency'],useful_need_kwh=solar_useful,
                            coverage_percent=100*solar_useful/total_need if total_need else 0.,
                            generator_input_scope='Výstup solární soustavy připadající na doložený budoucí odběr.',
                            source_basis=deepcopy(entry['solar_connection_basis'])))
                    elif 'integrated_store_output_kwh' in entry:
                        store_useful=entry['integrated_store_output_kwh']*entry['distribution_efficiency']*entry['emission_efficiency']
                        if store_useful>useful+1e-8:
                            raise ValueError(f'{zid}: pokrytí společným zásobníkem v části G překračuje užitečnou potřebu.')
                        useful=max(0.,useful-store_useful)
                    rows.append(dict(service=use,id='fitout:'+zid,carrier=entry['carrier'],kind='assessed_fitout_reference',
                        nominal_output_kw=None,generator_input_kwh=entry['generator_input_kwh'],
                        generation_factor=entry['generation_efficiency'],distribution_storage_efficiency=backup_distribution,
                        emission_efficiency=entry['emission_efficiency'],useful_need_kwh=useful,
                        coverage_percent=100*useful/total_need if total_need else 0.,
                        generator_input_scope='Budoucí soustava zóny vyhodnocená s referenčními parametry.'))
                if row['kind']=='assessed_fitout_reference':
                    _same(heatneed,0.,'G.fitout_'+use+'.ordinary_need')
                    continue
            if (shared_heat or {}).get('room_storage') is not None:
                room_store=shared_heat['room_storage']
                useful_from_store=room_store['useful_heat_from_store_kwh']
                if not 0.<=useful_from_store<=heatneed+1e-8:
                    raise ValueError('Výstup zásobníku v části G přesahuje potřebu společné soustavy.')
                heatneed=max(0.,heatneed-useful_from_store)
                ordinary_coverage=100*heatneed/total_need if total_need else 0.
                if room_store['store_output_kind']=='solar_only_output':
                    rows.append(dict(service=use,id='solar_thermal',carrier='onsite_solar_thermal',kind='solar_thermal',
                        nominal_output_kw=None,generator_input_kwh=room_store['store_output_kwh'],
                        generation_factor=1.,distribution_storage_efficiency=None,emission_efficiency=None,
                        useful_need_kwh=useful_from_store,coverage_percent=100*useful_from_store/total_need if total_need else 0.,
                        generator_input_scope='Výstup solárního zásobníku do místností před součtem s požadavkem ohřívače VZT.',
                        source_basis=deepcopy(room_store['source_basis'])))
            if use=='cooling' and row.get('fitout_shared_ahu_cooling_rows'):
                total=row['total_useful_cooling_with_ahu_kwh']
                cooling_rows=deepcopy(row['fitout_shared_ahu_cooling_rows'])
                for zid,entry in row.get('fitout_cooling_by_zone',{}).items():
                    cooling_rows.append(dict(service=use,id='fitout:'+zid,carrier='electricity',kind='assessed_fitout_reference',
                        nominal_output_kw=None,generator_input_kwh=entry['delivered_kwh'],generation_factor=entry['generation_factor'],
                        distribution_storage_efficiency=entry['distribution_efficiency'],emission_efficiency=entry['emission_efficiency'],
                        useful_need_kwh=entry['useful_need_kwh'],coverage_percent=100*entry['useful_need_kwh']/total if total else 0.))
                rest_need=total-math.fsum(r['useful_need_kwh'] for r in cooling_rows)
                rest_input=s['end_uses']['cooling']-math.fsum(r['generator_input_kwh'] for r in cooling_rows)
                if min(rest_need,rest_input)<-1e-8:
                    raise ValueError('Bilance G společných a samostatných chladicích zdrojů přesáhla vykázanou potřebu nebo spotřebu.')
                if max(rest_need,rest_input)>1e-8:
                    others=[r for r in technical['equipment_sources'] if r['branch']=='cooling']
                    cooling_rows.append(dict(service=use,id=use,carrier='electricity',kind='cooling',
                        nominal_output_kw=others[0]['nominal_output_kw'] if len(others)==1 else None,
                        generator_input_kwh=max(0.,rest_input),generation_factor=cfg['cooling_eer'] if len(others)==1 else None,
                        distribution_storage_efficiency=cfg['cooling_distribution'] if len(others)==1 else None,
                        emission_efficiency=cfg['cooling_emission'] if len(others)==1 else None,
                        useful_need_kwh=max(0.,rest_need),coverage_percent=100*max(0.,rest_need)/total if total else 0.))
                rows.extend(cooling_rows)
                continue
            if use=='cooling' and row.get('fitout_cooling_by_zone'):
                replacement=row['fitout_cooling_by_zone']
                remainder=heatneed-math.fsum(entry['useful_need_kwh'] for entry in replacement.values())
                if remainder < -1e-8:
                    raise ValueError('Užitečný chlad budoucích soustav přesahuje vypočtenou potřebu budovy.')
                for zid,entry in replacement.items():
                    rows.append(dict(service=use,id='fitout:'+zid,carrier='electricity',kind='assessed_fitout_reference',
                        nominal_output_kw=None,generator_input_kwh=entry['delivered_kwh'],
                        generation_factor=entry['generation_factor'],distribution_storage_efficiency=entry['distribution_efficiency'],
                        emission_efficiency=entry['emission_efficiency'],useful_need_kwh=entry['useful_need_kwh'],
                        coverage_percent=100*entry['useful_need_kwh']/heatneed if heatneed else 0.))
                if row['kind']=='assessed_fitout_reference':
                    _same(remainder,0.,'G.fitout_cooling.useful_need')
                    continue
                if sources:
                    raise ValueError('Budoucí a podrobně modelované chladicí zdroje vyžadují oddělené pokrytí.')
                input_=math.fsum(zone['cooling_kwh'] for zid,zone in s['zones'].items() if zid not in replacement)
                rows.append(dict(service=use,id=use,carrier=row['carrier'],kind=row['kind'],
                    nominal_output_kw=row['nominal_output_kw'],generator_input_kwh=input_,generation_factor=row['generation_factor'],
                    distribution_storage_efficiency=distribution,emission_efficiency=row['emission_efficiency'],
                    useful_need_kwh=max(0.,remainder),coverage_percent=100*max(0.,remainder)/heatneed if heatneed else 0.))
                continue
            if use=='dhw':
                losses=s['dhw_aggregate_loss_audit']
                residential_water=(s.get('fitout_shared_ahu_heating_plant') or {}).get('residential_dhw_coverage') or {}
                solar_water=residential_water.get('solar_store')
                if solar_water is not None:
                    covered=solar_water['useful_heat_kwh']
                    if not 0.<=covered<=heatneed+1e-8:
                        raise ValueError('Solární odběr v části G přesahuje užitečnou potřebu společné přípravy TV.')
                    heatneed=max(0.,heatneed-covered)
                    ordinary_coverage=100*heatneed/total_need if total_need else 0.
                    rows.append(dict(service=use,id='solar_thermal',carrier='onsite_solar_thermal',kind='solar_thermal',
                        nominal_output_kw=None,generator_input_kwh=covered,generation_factor=1.,
                        distribution_storage_efficiency=None,emission_efficiency=None,useful_need_kwh=covered,
                        coverage_percent=100*covered/total_need if total_need else 0.,
                        source_basis=deepcopy(solar_water['source_basis']),
                        generator_input_scope='Výstup výhradně solárního zásobníku na užitečný odběr společné přípravy TV.'))
                declared=facts.get('dhw_distribution_storage_efficiency')
                if declared:distribution=declared['value']
                elif losses.get('aggregate_pipe_replaced_by_detailed_network') or s.get('photovoltaic_thermal_store'):
                    raise ValueError('Pro podrobný rozvod nebo předehřev TV doložte vykazovací roční účinnost distribuce a akumulace jako template_facts.dhw_distribution_storage_efficiency se zdrojovou definicí rozsahu; účinnost samotného zdroje ani potrubí ji nenahrazuje.')
                else:
                    useful=heatneed if solar_water is not None else dhw_useful
                    need=useful+losses['annual_pipe_loss_kwh']+losses['annual_tank_loss_kwh']
                    distribution=useful/need if need else 1.
            chp=s.get('CHP_annual_physical')
            if chp is not None and use in chp['CHP_heat_by_service_kwh']:
                rows.append(_chp_service_row(chp,row,heatneed,distribution,row.get('CHP_coverage_percent') or 0.))
                if not any(chp['backup_heat_by_service_kwh'][use]):continue
                # A real declared backup remains a separate source row.
            if sources:
                output=math.fsum(v['useful_output_kwh'] for v in sources)
                residential = ((s.get('fitout_shared_ahu_heating_plant') or {}).get('residential_dhw_coverage')
                               if use == 'dhw' else (shared_heat or {}).get('residential_coverage'))
                if residential is not None:
                    by_source = residential['sources']
                    if set(by_source) != {source['id'] for source in sources}:
                        raise ValueError('V části G nesouhlasí zdroje obytného vytápění a jejich vypočtené pokrytí.')
                    _same(math.fsum(entry['useful_heat_kwh'] for entry in by_source.values()), heatneed,
                          'G.residential_coverage.useful_need')
                    expected_output = shared_heat['generator_output_need_kwh'] if use == 'heating' else output
                    expected_input = (shared_heat['generator_input_kwh'] + s['heating_unallocated_standby_input_kwh']
                        if use == 'heating' else math.fsum(entry['carrier_input_kwh'] for entry in sources))
                    _same(math.fsum(entry['generator_output_kwh'] for entry in by_source.values()),
                          expected_output, 'G.residential_coverage.generator_output')
                    _same(math.fsum(entry['generator_input_kwh'] for entry in by_source.values()),
                          expected_input, 'G.residential_coverage.generator_input')
                for source in sources:
                    equip=next(e for e in technical['equipment_sources'] if use in e['services'] and (e.get('source_id')==source['id'] or e['binding_id'].endswith('/'+source['id']) or len(sources)==1))
                    physical = residential['sources'][source['id']] if residential else None
                    covered = physical['useful_heat_kwh'] if physical else heatneed
                    measured_coverage=((shared_heat or {}).get('room_storage') or {}).get('central_useful_heat_by_source_kwh')
                    if physical is None and measured_coverage is not None:
                        covered=measured_coverage[source['id']]
                    coverage_percent = (ordinary_coverage*covered/heatneed if heatneed else 0.) if physical or measured_coverage is not None else (
                        ordinary_coverage*source['useful_output_kwh']/output if output else 0.)
                    rows.append(dict(service=use,id=source['id'],carrier=source['carrier'],kind=source['kind'],nominal_output_kw=equip['nominal_output_kw'],
                        generator_input_kwh=physical['generator_input_kwh'] if physical else source['carrier_input_kwh'],
                        generation_factor=equip['generation_factors'][use] if physical and use == 'heating' and
                            (residential.get('bivalent_dispatch', {}).get('primary_source_id') == source['id']
                             or residential.get('tabular_bivalent_witness', {}).get('primary_source_id') == source['id'])
                            else source['performance'],distribution_storage_efficiency=distribution,
                        emission_efficiency=row.get('emission_efficiency'),useful_need_kwh=covered,coverage_percent=coverage_percent,
                        **(dict(coverage_origin=residential['method']) if physical else {})))
            else:
                input_=shared_heat['generator_input_kwh'] if shared_heat is not None else math.fsum(
                    z['dhw_generator_input_kwh' if use=='dhw' else 'heating_generator_input_kwh' if use=='heating' else 'cooling_kwh']
                    for zid,z in s['zones'].items() if zid not in replacement_thermal)
                rows.append(dict(service=use,id=use,carrier=row['carrier'],kind=row['kind'],nominal_output_kw=row['nominal_output_kw'],generator_input_kwh=input_,
                    generation_factor=row['generation_factor'],distribution_storage_efficiency=distribution,emission_efficiency=row.get('emission_efficiency'),useful_need_kwh=heatneed,coverage_percent=ordinary_coverage))
        for boundary in dhw_systems.values():
            if 'heating_generation_sources' not in boundary:continue
            for existing in rows:
                if existing['service']=='heating':
                    existing['coverage_percent']=None
            for source in boundary['heating_generation_sources']:
                rows.append(dict(service='heating',id=source['source_id'],carrier=source['carrier'],
                    kind=source['kind'],nominal_output_kw=source['nominal_thermal_output_kw'],
                    generator_input_kwh=source['annual_carrier_input_kwh'],
                    generation_factor=source['generation_efficiency'],distribution_storage_efficiency=None,
                    emission_efficiency=None,useful_need_kwh=actual['thermal']['annual_heating_need_kwh'],
                    coverage_percent=None,system_id=boundary['system_id'],
                    generator_input_scope='Hodinové vstupy zdroje pro nabíjení společného zásobníku v režimu vytápění.'))
        output=dict(rows=rows,volume=volume+math.fsum(entry['draw_l'] for entry in future_water.values())/1000,
                    useful=dhw_useful+fitout_dhw_need)
        if dhw_systems:output['dhw_systems']=dhw_systems
        return output
    sr=attempt('G','used_service_operands/generator_inputs',service_rows)
    if sr:data['G'].update(services=sr['rows'],dhw_volume_m3=sr['volume'],dhw_useful_kwh=sr['useful'])
    if sr and sr.get('dhw_systems'):data['G']['dhw_systems']=sr['dhw_systems']
    from .penb_detailed_ahu_models import selected as detailed_AHU_selected
    detailed_ventilation=detailed_AHU_selected((s.get('active_systems_design')or {}).get('ahu',{}).get('actual'))
    if detailed_ventilation:
        from .penb_detailed_ahu_services import formal_fan_rows
        fan_rows=attempt('G','physical_AHU_fans_actual_source',lambda:formal_fan_rows(s))
        if fan_rows is not None:data['G']['ventilation']=fan_rows
        data['G']['ventilation_auxiliary_mwh']=(s.get('active_systems_source_ports')or {}).get('additional_ventilation_electricity_kwh',0.)/1000
    for row in ([]if detailed_ventilation else (presentation.get('systems') or {}).get('ventilation',[])):
        if not row['present']:continue
        def vent(row=row):
            zid=row['zone_id'];flow=operands[zid]['mechanical_flow_m3_h'];hours=sum(v>0 for v in flow);volume=math.fsum(flow);use=cfg['zones'][zid]
            fact=(facts.get('seasonal_recovery_efficiency_by_zone') or {}).get(zid);audit=actual['thermal'].get('passive_heat_recovery_audit',{}).get(zid)
            if fact:eta=fact['value'];basis='Doložená sezonní účinnost: '+fact['source_basis']['locator']
            elif row['heat_recovery_active_choice']=='predictive_passive_component' and audit and 'design-flow' in audit['selected_method'] and 'no-control-no-frost' in audit['method']:
                comp=use['passive_balanced_heat_recovery'];design=comp['design_flow_m3_h']
                if any(v>0 and not math.isclose(v,design,rel_tol=1e-10,abs_tol=1e-8) for v in flow):raise ValueError('Proměnný průtok nelze vykázat návrhovou účinností jako sezonní.')
                _same(volume,audit['eligible_annual_volume_m3'],'G.recovery_volume')
                eta=comp['design_temperature_efficiency'];basis='Ekvivalentní sezonní teplotní účinnost pouze této konstantní návrhové větve, bez řízení a námrazy; není referenčním ηH,hr,R.'
            elif row['heat_recovery_active_choice']=='legacy_scalar':eta=row['declared_heat_recovery_efficiency'];basis='Použitý konstantní činitel vykázán jen v rozsahu přijaté konstantní větve.'
            elif row['heat_recovery_active_choice']=='assessed_fitout_reference':
                eta=row['declared_heat_recovery_efficiency'];basis='Roční referenční činitel ZZT budoucí soustavy podle § 4 odst. 9 písm. f) a přílohy 1.'
            elif row['heat_recovery_active_choice']=='source_bound_active_AHU':
                active=s['active_systems_design']['ahu']['actual'];design=next(z for z in active['zones'] if z['zone_id']==zid)
                if design['sensible_recovery_efficiency']==0. or all(v==1. for v in design['recovery_operation_fraction']):
                    eta=design['sensible_recovery_efficiency'];basis='Ekvivalentní účinnost pouze zdrojově zadané konstantní provozní větve bez proměnného bypassu a námrazy; nejde o záměnu jmenovitého a ročního referenčního parametru.'
                else:raise ValueError('Proměnná aktivní VZT vyžaduje samostatně doloženou sezonní účinnost pro sloupec G.')
            else:raise ValueError('Doložte sezonní účinnost ZZT z použité proměnné hodinové soustavy; jmenovitá účinnost ji nenahrazuje.')
            # Constant SFP fan model: control is represented in the source flow;
            # no separate speculative speed-control correction is invented.
            if row['heat_recovery_active_choice']=='assessed_fitout_reference':
                from .penb_ventilation_fans import per_fan_power_w
                annual_mwh=math.fsum(per_fan_power_w(v,row['nominal_flow_m3_h'],1500.,reference=True) for v in flow)*row['fan_count']/1e6
            else:
                annual_mwh=s['end_uses']['ventilation']/1000 if len([z for z in cfg['zones'].values() if z['mechanical_ventilation']])==1 else volume/3600*row['sfp_ws_m3']*row['fan_count']/1e6
            return dict(zone_id=zid,nominal_flow_m3_h=row['nominal_flow_m3_h'],operating_mean_flow_m3_h=volume/hours if hours else 0.,runtime_percent=hours/8760*100,
                annual_mwh=annual_mwh,
                seasonal_recovery_efficiency=eta,recovery_basis=basis,system_sfp_ws_m3=row['sfp_ws_m3']*row['fan_count'],fan_count=row['fan_count'],control_factor=1.)
        item=attempt('G','ventilation.'+row['zone_id'],vent)
        if item:data['G']['ventilation'].append(item)
    for row in (presentation.get('systems') or {}).get('lighting',[]):
        if not row['present']:continue
        def lighting(row=row):
            factors=lighting_reporting_factors(result,cfg,row['zone_id'])
            return dict(**row,area_m2=metadata['zone_reference_areas_m2'][row['zone_id']],factors=factors)
        item=attempt('G','lighting.'+row['zone_id']+'.four_correction_factors',lighting)
        if item:data['G']['lighting'].append(item)
    def requirements():
        r=presentation['requirements'];selected=[];branch_id=None
        if r['applicable']:
            if r['reference_contract']['evaluation']=='new_building':selected=list(r['checks']);branch_id='new_building_all_three'
            else:
                successful=r.get('successful_alternatives') or []
                if successful:
                    branch=next(b for b in r['branches'] if b['id']==successful[0]);selected=list(branch['checks']);branch_id=branch['id']
                elif r.get('branches'):
                    # A failed applicable route is NE, never X. Show the
                    # first fully assessed route and retain every alternative
                    # verdict; their OR is not converted into an AND.
                    branch=next((b for b in r['branches'] if b.get('complete')),r['branches'][0]);selected=list(branch['checks']);branch_id=branch['id']
                else:raise ValueError('Požadavek se uplatňuje, ale chybí konkrétní posuzovaná cesta §6.')
        role='requirement' if r['applicable'] else 'classification'
        return dict(selected_checks=selected,selected_branch_id=branch_id,branches=deepcopy(r.get('branches',[])),nonbinding_checks=[x for x in r.get('checks',[]) if x not in selected],
            zones=[dict(**z,residential=cfg['zones'][z['id']]['residential'],profile=cfg['zones'][z['id']]['profile_id']) for z in result['reference_primary_by_purpose'][role]['zones']],
            reduction_percent=result['reference_primary_by_purpose'][role]['reduction_percent'],
            reference_role=role,reference_parameters=result['reference_calculations'][role]['audit']['parameters'],
            classification_parameters=result['reference_calculations']['classification']['audit']['parameters'],
            applicability_reason=r.get('reason') or r['reference_contract']['source_locator'],
            **(dict(statutory_exemption=deepcopy(r['statutory_exemption'])) if r.get('statutory_exemption') else {}))
    data['I']=attempt('I','reference_primary_by_purpose/selected_requirement_branch',requirements)
    def effects():
        report=presentation['measures']
        if not isinstance(report,dict):
            raise ValueError('Doložte soubor doporučených opatření a jeho společný přepočet potřeb a spotřeb pro část H.')
        if not report['required']:return dict(required=False,reason=report['reason'])
        output={};key=report['combined_case_key'];steps={}
        scope=(result.get('document_context') or {}).get('alternatives_evaluation_scope')
        if not scope or scope.get('scope')!='after_recommended_steps_1_3':
            raise ValueError('Doložte zdrojové posouzení alternativních systémů na stavu po doporučených krocích1–3; původní posudek se pouhým přejmenováním nepřenáší.')
        from .penb_normative import Basis
        Basis.model_validate(scope['source_basis'])
        if scope['combined_case_input_sha256']!=report['combined_case_input_sha256']:
            raise ValueError('Zdrojový rozsah posouzení alternativ není svázán se společným souborem opatření.')
        baseline_key=scope.get('baseline_case_key') or key
        if report['package']['included_alternative_ids'] and baseline_key==key:
            raise ValueError('Posouzení KROK4 potřebuje výpočtový stav po krocích1–3 před započtením zařazené alternativy; konečný soubor již tuto alternativu obsahuje.')
        baseline=result['cases'][baseline_key]
        if baseline_key!=key and baseline['thermal']['input_sha256']!=scope.get('baseline_case_input_sha256'):
            raise ValueError('Baseline před alternativami není svázán s vlastním fyzikálním přepočtem.')
        for alternative in presentation['alternatives']:
            if alternative['technical']:
                if alternative.get('inputs_origin')=='fresh_source_bound_comparison':
                    from . import penb_chp_alternative_reporting
                    penb_chp_alternative_reporting.verify_resolved_assessment(
                        result,cfg,alternative,baseline_case_key=baseline_key)
                _same(alternative['inputs']['before_nonrenewable_primary_kwh'],baseline['systems']['annual_nonrenewable_primary_kwh'],'H.alternative_baseline.'+alternative['id'])
        changes=(result.get('pipeline_request') or {}).get('measures_package') or {}
        for measure in report['package']['measures']:
            stage=measure.get('reporting_step');paths=[c['path'] for c in changes.get('changes',[]) if c['id']==measure['id']]
            if stage is None and paths:
                types=set('envelope' if path.startswith(('constructions.','ground_basements.','ground_slab.','glazing_','element_shading.')) else 'recovery' if 'heat_recovery' in path else 'systems' for path in paths)
                if len(types)==1:stage=next(iter(types))
            if stage is None:raise ValueError('Doložte reporting_step envelope/recovery/systems pro opatření '+measure['id']+'; název opatření neurčuje právní vykazovací krok.')
            steps[measure['id']]=stage
        for role in ('actual',key):
            case=result['cases'][role];used=result['case_document_operands'][role]
            if used['payload_sha256']!=digest(used['zones']):raise ValueError('Změněný hodinový podklad vody souboru opatření.')
            expected_config=digest(cfg) if role=='actual' else result['combined_measures_review']['configuration_sha256']
            if used['configuration_sha256']!=expected_config:raise ValueError('Vodní podklad souboru opatření patří jiné konfiguraci.')
            future_water={zid:row['dhw'] for zid,row in case['systems'].get('fitout_heat_water_by_zone',{}).items() if 'dhw' in row}
            water=used['hot_water'];volume=math.fsum(math.fsum(row['dhw_l']) for zid,row in used['zones'].items() if zid not in future_water)
            q=volume*4.18*(water['hot_c']-water['cold_c'])/3600 if water['enabled'] else 0.
            for zid,entry in future_water.items():
                _same(math.fsum(used['zones'][zid]['dhw_l']),entry['draw_l'],'H.fitout_dhw.'+zid+'.volume')
                q+=entry['useful_need_kwh']
            output[role]=dict(needs_kwh=case['thermal']['annual_heating_need_kwh']+case['thermal']['annual_cooling_need_kwh']+q,
                delivered_kwh=case['systems']['annual_delivered_kwh'],primary_kwh=case['systems']['annual_nonrenewable_primary_kwh'])
        before=output['actual'];after=output[key]
        return dict(required=True,before=before,after=after,savings={k:before[k]-after[k] for k in before},area_m2=area,measure_steps=steps,
            before_class=report['before_class'],after_class=report['result_class'],alternatives_scope=scope)
    data['H']=attempt('H','case_document_operands/combined_before_after_needs',effects)
    def nzeb():
        from .penb_normative import classify
        indicators=result['indicators']['actual']
        # All classification references are NZEB2022 regardless of purpose.
        params=result['reference_calculations']['classification']['audit']['parameters']
        if params['requirement_regime']!='nzeb_2022':raise ValueError('Grafické hodnocení vyžaduje referenci nové budovy po2022 i při prodeji/pronájmu.')
        return all(indicators[k]['actual']<=indicators[k]['reference'] for k in ('nonrenewable_primary','delivered','mean_u'))
    data['nzeb_2022_satisfied']=attempt('graphic','classification_reference_NZEB2022',nzeb)
    def software():
        climate=result['source_data_hashes']['climate'];method=actual['thermal'].get('engine') or actual['thermal'].get('method')
        if not method:method='Hodinový tepelný přepočet ISO52016, konkrétní použité metody doloženy v samostatné výpočetní příloze'
        if metadata.get('part_of_project_documentation'):
            project=metadata['project_documentation']
            for key in ('developer_identification_number','general_designer_identification_number'):
                if key not in project:raise ValueError('V části J doložte IČ nebo výslovně nepřidělené IČ: '+key)
        return dict(name='RE:BUILD PENB',version=result['version'],implementation_sha256=result['implementation_sha256'],method=method,
            climate='České referenční hodinové klima MPO ENB2023; SHA-256 '+climate,
            profiles_sha256=result['source_data_hashes']['profiles'],calendar_sha256=result['source_data_hashes']['calendar'])
    data['J']=attempt('J','software/version/climate/method/project_identification',software)
    # Conditional statutory installations must be fully represented before a
    # complete client document is claimed, not merely mentioned in an annex.
    technical=presentation.get('systems') or {}
    for key in ('cogeneration','active_AHU','humidity','shared_cold_storage_humidity'):
        data['G'][key]=deepcopy(technical.get(key,[]))
        for index,row in enumerate(data['G'][key]):
            for field in row.get('missing_fields',[]):
                missing.append(dict(section='G',path=key+'.'+str(index)+'.'+field,reason='Chybí doložený údaj skutečně použité soustavy.'))
    for key in ('district_supply',):
        if s.get(key):missing.append(dict(section='G',path='template_installation.'+key,reason='Pro aktivní instalaci doplňte ověřené vykazovací sloupce aktuální přílohy4: '+key))
    def photovoltaic():
        if not (presentation.get('systems') or {}).get('pv',{}).get('present'):return dict(present=False)
        pv=cfg['pv'];declared=facts.get('photovoltaic') or {};peak=pv['normative_production']['peak_power']
        panel_area=declared.get('effective_total_area_m2') or peak.get('net_area_m2')
        efficiency=declared.get('module_efficiency') or peak.get('peak_power_coefficient_kw_m2')
        needed=[k for k,value in [('module_count',declared.get('module_count')),('effective_total_area_m2',panel_area),('module_efficiency',efficiency)] if value is None]
        if needed:raise ValueError('Doložte povinné sloupce G/FVE v template_facts.photovoltaic: '+', '.join(needed)+'. Instalovaný kWp sám počet, plochu ani účinnost neurčuje.')
        generation=s['storage']['photovoltaic_production_audit']['resolved_peak_power_kw']
        battery=pv.get('battery_subsystem');thermal=pv.get('thermal_preheater');totals=s['storage']['totals']
        benefit=s['carrier_end_uses_kwh'].get('onsite_solar',{})
        return dict(present=True,**declared,capacity_kwp=generation,collector_area_m2=panel_area,panel_efficiency=efficiency,
            reported_battery_type=(declared.get('battery_type') or 'Elektrické bateriové úložiště; chemie není uvedena') if battery else 'X',
            battery_capacity_kwh=battery['battery']['usable_capacity_kwh'] if battery else 0.,
            thermal_store_l=thermal['store']['volume_l'] if thermal else 0.,
            annual_generation_kwh=totals['pv_kwh'],annual_credited_solar_input_kwh=math.fsum(benefit.values()),
            annual_grid_primary_displacement_kwh=math.fsum(benefit.values())*s['carrier_factors']['electricity']+s['export_credit_kwh'],
            primary_benefit_basis='Přímý účetní příspěvek náhrady síťového vstupu v knize PENB a výslovný zápočet přetoku; nejde o nový kontrafaktuální přepočet celé budovy bez FVE.')
    data['G']['pv']=attempt('G','configuration.document_data.template_facts.photovoltaic',photovoltaic)
    if s.get('solar_thermal') is not None:
        from . import penb_solar_reporting
        solar=attempt('G','solar_thermal.reporting',lambda:penb_solar_reporting.installation(s))
        # Missing product facts mean an incomplete installed system, not X.
        data['G']['solar_thermal']=solar or dict(present=True,incomplete=True)
    return data,missing


def evaluate(result, configuration=None, *, _source_H_review=None, _annual_E_review=None):
    """Rebuild fields from current operands; ignore saved readiness booleans.

    Missing/malformed data are returned as concrete blockers so the pipeline
    can ask for facts. This function never grants calculation acceptance.
    """
    from . import penb_document,penb_protocol_acceptance as mapping,penb_gain_attribution,penb_requirements,penb_measures
    cfg=configuration if configuration is not None else result.get('configuration',{})
    cfg=cfg.model_dump(mode='json') if hasattr(cfg,'model_dump') else deepcopy(cfg)
    area=result.get('energy_reference_area_m2')
    source={**result,'configuration':cfg};missing=[];checks=[]
    presentation={'energy_reference_area_m2':area}
    def block(section,path,reason):
        missing.append(dict(section=section,path=path,reason=reason))
    def attempt(section,path,fn):
        try:return fn()
        except (ValueError,TypeError,KeyError,AttributeError,IndexError) as error:
            if hasattr(error,'errors'):
                details=error.errors(include_url=False,include_context=False,include_input=False)
                reason='Chybí nebo je neplatný údaj: '+', '.join(path+'.'+'.'.join(str(v) for v in row['loc']) for row in details[:4])
            else:reason=str(error)
            block(section,path,reason);return None
    from . import penb_dhw_reporting_admission
    metadata=attempt('A','configuration.document_data',lambda:penb_document.DocumentData.model_validate(cfg.get('document_data')))
    if metadata:
        metadata=metadata.model_dump(mode='json')
        if not metadata.get('postal_code'):block('graphic','configuration.document_data.postal_code','Doplňte PSČ adresy budovy.')
        attempt('A','configuration.document_data.zone_reference_areas_m2',lambda:_same(math.fsum(metadata['zone_reference_areas_m2'].values()),area,'zone_reference_areas'))
        if set(metadata['zone_reference_areas_m2'])!=set(cfg.get('zones',{})):
            block('A','configuration.document_data.zone_reference_areas_m2','Plochy musí přesně pokrývat aktuální zóny.')
        old=result.get('protocol',{}).get('metadata')
        if old is not None:
            normalized=attempt('A','protocol.metadata',lambda:penb_document.DocumentData.model_validate(old).model_dump(mode='json'))
            if normalized!=metadata: block('A','protocol.metadata','Uložená identifikace neodpovídá aktuální konfiguraci.')
    presentation['metadata']=metadata
    energies=attempt('B/C/D','cases.actual.systems',lambda:mapping.energy_tables(source))
    witness=attempt('B/C/D','independent_energy_witness',lambda:independent_energy_witness(source))
    if witness:checks.append(dict(id='independent_energy_witness',status='passed',**witness))
    if energies and not all(energies['data_available'].values()):
        block('C','cases.actual.systems.net_primary_carrier_end_uses_kwh','Chybí doložené rozdělení čisté primární energie mezi účely.')
    presentation['energy']=energies
    presentation['graphic']=attempt('graphic','indicators.actual',lambda:mapping.graphic_data(source))
    envelope=attempt('F','envelope_elements',lambda:mapping.envelope_table(source))
    if envelope and not envelope['complete_row_data']:
        for row in envelope['rows']:
            for field in row['missing_fields']:block('F','envelope.'+row['id']+'.'+field,'Chybí doložená hodnota obálky.')
        if not any(r['section']=='F' for r in missing):block('F','envelope_elements','Chybí úplné vykazované konstrukce obálky.')
    presentation['envelope']=envelope
    systems=attempt('G','configuration.document_data.equipment_metadata',lambda:mapping.systems_table(source))
    if systems and not systems['complete_row_data']:
        for group in ('services','equipment_sources','ventilation','lighting'):
            for index,row in enumerate(systems.get(group,[])):
                for field in row.get('missing_fields',[]):block('G',group+'.'+str(index)+'.'+field,'Chybí doložený vykazovaný údaj soustavy.')
        if not any(r['section']=='G' for r in missing):block('G','systems','Vykazované údaje soustav nejsou úplné.')
    presentation['systems']=systems
    section_e=(result.get('interior_gain_attribution') or {}).get('section_E')
    presentation['section_E']=deepcopy(section_e)
    actual=source['cases']['actual']
    annual_E_complete=False
    checked_heating=None
    checked_humidity=None
    from . import penb_section_e_acceptance
    active_E_source=source.get('section_e_active_source') or source.get('section_e_active_air_source')
    heating_annual=section_e.get('heating_annual_gains') if isinstance(section_e,dict) else None
    if heating_annual is not None:
        witness=_annual_E_review or (lambda:penb_section_e_acceptance.verify_annual_heating(actual,heating_annual,cfg,
            source['original_services_for_reporting'],active_source=active_E_source))
        checked_heating=attempt('E','heating_annual_gains',witness)
        if checked_heating is None:
            presentation['section_E'].pop('heating_annual_gains',None)
        else:
            presentation['section_E']['heating_annual_gains']=checked_heating
            if 'useful_gains_kwh' in checked_heating:
                checks.append(dict(id='section_E_heating_annual_gains_witness',status='passed'))
            if (penb_section_e_acceptance.annual_candidate(section_e)
                    and attempt('E','heating_annual_scope',lambda:penb_section_e_acceptance.heating_only(
                        actual,cfg,active_E_source))):
                def check_complete_heating():
                    penb_section_e_acceptance.verify_annual_balance(actual,checked_heating)
                    return True
                annual_E_complete=attempt('E','heating_annual_balance',check_complete_heating) is True
                if annual_E_complete:
                    presentation['section_E']['cooling']=dict(applicable=False,data_available=True)
    humidity_balance=section_e.get('humidity_sensible_balance') if isinstance(section_e,dict) else None
    from .penb_future_fitout import raw_reference
    selected_humidity={zid for zid,use in cfg.get('zones',{}).items()
        if (choice:=raw_reference(use,'humidity')) and (choice.get('humidity_design') or {}).get('room_effects') is not None}
    if selected_humidity or humidity_balance is not None or actual['systems'].get('fitout_humidity_coupling'):
        from . import penb_section_e_humidity
        def humidity_witness():
            if _annual_E_review and penb_section_e_acceptance.has_local_humidity(actual) and cfg.get('include_gain_attribution'):
                current=_annual_E_review('humidity')
            else:
                current=penb_section_e_humidity.calculate(actual,include_load_effect=bool(cfg.get('include_gain_attribution')))
            if current is None or current!=humidity_balance or set(current['zones'])!=selected_humidity:
                raise ValueError('Vykázané teplo úpravy vlhkosti neodpovídá aktuální režimové bilanci.')
            return current
        checked_humidity=attempt('E','humidity_sensible_balance',humidity_witness)
        if checked_humidity is None and isinstance(presentation['section_E'],dict):
            presentation['section_E'].pop('humidity_sensible_balance',None)
        if checked_humidity is not None:
            checks.append(dict(id='section_E_humidity_native_mode_witness',status='passed'))
            if (checked_heating and penb_section_e_acceptance.has_local_humidity(actual)
                    and attempt('E','heating_annual_scope',lambda:penb_section_e_acceptance.heating_only(
                        actual,cfg,active_E_source,allow_local_humidity=True))):
                def check_humid_heating():
                    penb_section_e_acceptance.verify_annual_balance(actual,checked_heating)
                    return True
                annual_E_complete=attempt('E','heating_annual_balance',check_humid_heating) is True
                if annual_E_complete:
                    presentation['section_E']['cooling']=dict(applicable=False,data_available=True)
    outdoor_air = section_e.get('cooling_outdoor_air') if isinstance(section_e, dict) else None
    if outdoor_air is not None:
        def outdoor_air_witness():
            if _annual_E_review:
                return _annual_E_review('cooling')
            return penb_section_e_acceptance.verify_cooling_replay(actual,outdoor_air,cfg,
                source['original_services_for_reporting'],source['energy_reference_area_m2'],active_source=active_E_source)

        checked_cooling=attempt('E','cooling_outdoor_air',outdoor_air_witness)
        if checked_cooling is None:
            presentation['section_E'].pop('cooling_outdoor_air', None)
        else:
            checks.append(dict(id='section_E_outdoor_air_cooling_witness', status='passed'))
            if penb_section_e_acceptance.cooling_required(actual):
                def check_complete_cooling():
                    if (humidity_balance or penb_section_e_acceptance.humidity_required(actual,active_E_source)) and (
                            not checked_humidity or not penb_section_e_acceptance.has_local_humidity(actual)):
                        raise ValueError('Pro tuto úpravu vlhkosti chybí doložený společný roční přepočet části E.')
                    penb_section_e_acceptance.verify_cooling_balance(actual,checked_cooling,source['energy_reference_area_m2'])
                    if penb_section_e_acceptance.heating_required(actual):
                        penb_section_e_acceptance.verify_annual_balance(actual,checked_heating)
                    return True
                annual_E_complete=attempt('E','cooling_annual_balance',check_complete_cooling) is True
                if annual_E_complete:
                    presentation['section_E']['heating_applicable']=penb_section_e_acceptance.heating_required(actual)
    if not annual_E_complete and not penb_gain_attribution.complete_reporting_data(
            section_e,expected_actual_input_sha256=actual['thermal'].get('input_sha256')):
        block('E','interior_gain_attribution.section_E','Chybí úplná zdrojově rekonstruovatelná bilance tepelných toků.')
    if (source.get('pipeline_request') or {}).get('alternative_study_id') is not None:
        from . import penb_h_study_document
        from .penb_assessment_models import Assessment
        source_H=attempt('H','source_H_study_witness',_source_H_review or
            (lambda:penb_h_study_document.fresh(source,Assessment.model_validate(cfg))))
        alternatives=source_H['assessments'] if source_H else []
    else:
        alternatives=[]
        from . import penb_chp_alternative_reporting
        if result.get('chp_alternative_cases') is not None:
            attempt('H','chp_alternative_cases/source_inventory',lambda:penb_chp_alternative_reporting.validate_inventory(source,cfg))
        for index,item in enumerate(cfg.get('alternative_assessments',[])):
            value=attempt('H','configuration.alternative_assessments.'+str(index),lambda item=item:penb_chp_alternative_reporting.resolve_assessment(source,cfg,item))
            if value:alternatives.append(value)
    if len(alternatives)!=4 or len({r['id'] for r in alternatives})!=4 or {r['system'] for r in alternatives}!={'renewables','cogeneration','district_heat','heat_pump'} or any(r['status']=='incomplete' for r in alternatives):
        block('H','configuration.alternative_assessments','Doplňte úplné posouzení všech čtyř alternativ podle §7 v použitelné větvi.')
    presentation['alternatives']=alternatives
    # The policy evaluator owns §8 legality and synergy. No provisional
    # research saving or client "approved" boolean can stand in for it.
    presentation['measures']=attempt('H','configuration.document_data.recommended_package',lambda:measures_report(source,cfg,alternatives))
    if metadata and (presentation['measures'] or {}).get('required') is not False and not metadata.get('implementation_information_sources'):
        block('J','configuration.document_data.implementation_information_sources','Doložte informační zdroj k realizaci, nákladům a financování navržených opatření podle §9(2)(i).')
    route=cfg.get('requirement_route')
    def requirement():
        if cfg.get('requirement_exemption_scope') is not None:
            from . import penb_requirement_context
            from .penb_assessment_models import Assessment
            return penb_requirement_context.calculate(Assessment.model_validate(cfg),None)
        contract=penb_requirements.reference_contract(route)
        indicators=result['indicators']['actual'] if not contract['requirement_applicable'] else result.get('requirement_indicators')
        if indicators is None:raise ValueError('Chybí samostatná požadavková reference.')
        if (cfg.get('envelope_design') or {}).get('refrigerated_zones'):
            from . import penb_requirement_context
            from .penb_assessment_models import Assessment
            return penb_requirement_context.calculate(Assessment.model_validate(cfg),indicators)
        return penb_requirements.calculate(route,indicators)
    requirements=attempt('I','configuration.requirement_route',requirement)
    if requirements and requirements['applicable'] and requirements['all_applicable_requirements_satisfied'] is None:
        block('I','requirement_indicators','Plnění požadavků není rozhodnutelné.')
    presentation['requirements']=requirements
    signature=result.get('protocol',{}).get('signature_block')
    if not isinstance(signature,dict) or not set(SIGNATURE_FIELDS)<=set(signature):
        block('K','protocol.signature_block','Chybí prázdný blok údajů a podpisu specialisty.')
    elif any(signature.values()):
        block('K','protocol.signature_block','Nepodepsaný dokument nesmí předstírat údaje, evidenci, datum ani podpis specialisty.')
    presentation['signature_block']={k:'' for k in SIGNATURE_FIELDS}
    formal,template_missing=formal_data(source,cfg,presentation)
    DHW_reporting=penb_dhw_reporting_admission.document_reporting_review(cfg,
        actual_case=(source.get('cases')or{}).get('actual'),
        original_services=source.get('original_services_for_reporting'),
        document_operands=source.get('document_operands'),formal=formal,
        solar_system=(source.get('pipeline_request') or {}).get('solar_thermal'))
    if DHW_reporting['status']!='not_applicable':
        presentation['DHW_document_reporting_review']=DHW_reporting
    if DHW_reporting['reporting_pending']:
        block('G',DHW_reporting['id'],DHW_reporting['reason'])
        if DHW_reporting.get('indicator_port_status')=='source_port_review_failed':
            block('G','DHW_current_thermal_source_ports',DHW_reporting['indicator_port_failure'])
    DHW_G_comparison=DHW_reporting.get('formal_G_comparison')
    if DHW_G_comparison is not None:
        DHW_reporting['formal_G_comparison']=DHW_G_comparison
        DHW_reporting['formal_G_comparison_status']=DHW_G_comparison['status']
        if DHW_G_comparison['status']=='existing_G_thermal_columns_match_current_source_ports':
            checks.append(dict(id='DHW_current_thermal_source_ports',**DHW_G_comparison))
    formal=penb_dhw_reporting_admission.annotate_reporting_formal(formal,DHW_reporting)
    presentation['formal']=formal
    config_sha=attempt('A','configuration_sha256',lambda:digest(cfg))
    fields_complete=not missing
    sections=[dict(id=id_,title=title,content_available=not any(r['section']==id_ or id_ in r['section'].split('/') for r in missing),
        source_paths=list(FIELD_MAP[id_]),signature_intentionally_blank=id_=='K') for id_,title in SECTION_TITLES.items()]
    return dict(version=VERSION,fields_complete=fields_complete,status='content_complete' if fields_complete else 'missing_content',
        missing_fields=missing,blockers=[dict(id='document_content_'+str(i),scope='document',**row) for i,row in enumerate(missing)],
        sections=sections,field_map=deepcopy(FIELD_MAP),presentation=presentation,independent_checks=checks,
        source_url=SOURCE_URL,source_locator=SOURCE_LOCATOR,source_artwork_current_version_verified=True,
        current_template_source=deepcopy(CURRENT_TEMPLATE_SOURCE),current_template_version=TEMPLATE_VERSION,
        current_template_fields_complete=not template_missing,
        current_template_verified=fields_complete and not template_missing,
        current_template_review_scope='Aktuální předepsaný obsah a uspořádání; konkrétní PDF musí následně projít vlastním obsahovým a souřadnicovým přezkumem, nejde o pixelově identickou reprodukci ani vydání průkazu.',
        template_missing_fields=template_missing,
        template_blockers=[dict(id='current_template_'+str(i),scope='document_template',**row) for i,row in enumerate(template_missing)],
        exact_official_artwork_acceptance_not_claimed=True,
        configuration_sha256=config_sha,
        **(dict(DHW_document_reporting_review=DHW_reporting) if DHW_reporting['status']!='not_applicable' else {}),
        calculation_methods_accepted=False,can_issue=False)
