"""Current Annex4 G: source-bound solar product and thermal-port readout.

No annual solve, energy rewrite, guessed product facts or calibration.
Method3 store-inlet heat is explicitly distinguished from a solar-only
store outlet and from the full output of a backup-heated mixed tank.
These document fields cannot approve the physical calculation method.
"""
import math
from numbers import Real
from .penb_solar_thermal_hourly import System, auxiliary_equation_comparison
from .penb_dhw_reporting_heat_ports import require,close,balance,year as strict_year,digest


def year(values,label,*,signed=False):
    # In-process native source books contain NumPy real scalars; their JSON
    # replay contains Python floats. Normalize that transport distinction,
    # without accepting strings, booleans, NaNs or altering any source vector.
    return strict_year([float(v) if isinstance(v,Real) and not isinstance(v,bool) else v
        for v in values],label,signed=signed)


def _verify_integrated_storage_boundary(book, store):
    if store.initialization is None:
        require(book['periodic_temperature_error_k']<1e-8,'Chybí periodický stav společného zásobníku.')
        return {}
    require(book.get('storage_state_boundary')=='method_a_declared_heater_setpoints'
        and book.get('periodic_temperature_error_k') is None,
        'Počáteční nastavení dohřevů vyžaduje vlastní stavovou hranici.')
    initial = store.initial_temperatures()
    final = book['hourly'][-1]['layer_temperatures_c']
    require(book['initial_layer_temperatures_c']==initial and book['final_layer_temperatures_c']==final
        and len(final)==len(initial),'Počáteční nebo konečné teploty neodpovídají zásobníku Method A.')
    capacity = store.layout.store.capacities()
    cold = store.layout.cold_c
    start = math.fsum(c*(t-cold) for c,t in zip(capacity,initial))
    end = math.fsum(c*(t-cold) for c,t in zip(capacity,final))
    close(book['initial_stored_heat_kwh'],start,'Chybná počáteční zásoba tepla.')
    close(book['final_stored_heat_kwh'],end,'Chybná konečná zásoba tepla.')
    close(book['annual']['storage_change_kwh'],end-start,'Změna zásoby tepla neodpovídá teplotám vrstev.')
    return dict(initial_stored_heat_kwh=start,final_stored_heat_kwh=end,
        initial_stock_energy_origin_inferred=False)


def installation(systems):
    book=systems.get('solar_thermal')
    if book is None:return dict(present=False)
    s=System.model_validate(book['input']);r=s.reporting
    if r is None:
        raise ValueError('Doložte solar_thermal.reporting: typ a počet kolektorů, plochu apertury, definici referenční plochy účinnostních parametrů a zdroj zvolené hranice vykázaných zisků.')
    rows=book['hourly'];require(len(rows)==8760,'Solární tabulka G vyžaduje úplnou aktuální roční osu.')
    for k in ('collector_kwh','accepted_solar_kwh','heating_kwh','dhw_kwh','store_loss_kwh','storage_change_kwh'):
        values=year([h[k] for h in rows],k,signed=k in ('store_loss_kwh','storage_change_kwh'))
        close(book['annual'][k],math.fsum(values),'Uložený solární roční součet neodpovídá hodinám: '+k)
    pump_audit = {}
    if any('pump_runtime_h' in row for row in rows):
        require(all('pump_runtime_h' in row for row in rows),
            'Doba chodu solárního čerpadla musí pokrývat všechny hodiny.')
        try:
            actual = auxiliary_equation_comparison(s.collector, rows)
        except ArithmeticError as error:
            raise ValueError(str(error)) from error
        recorded = book['auxiliary_equation_comparison']
        for key in ('applied_pump_runtime_h','applied_pump_kwh','printed_pump_kwh'):
            close(recorded[key],actual[key],'Nesouhlasí výkaz solárního čerpadla: '+key)
        close(book['annual']['pump_kwh'],actual['applied_pump_kwh'],
            'Roční spotřeba solárního čerpadla neodpovídá hodinám.')
        pump_audit = dict(auxiliary_equation_comparison=actual)
    a=book['annual'];shared=s.method_a_store is not None
    source_heat_key=('source_heat_kwh' if shared and s.method_a_store.source_conversions is not None
                     else 'resistance_input_kwh')
    source_heat=0.
    if shared:
        source_heat=math.fsum(year([h[source_heat_key] for h in rows],'Heat at storage source ports'))
        close(source_heat,a[source_heat_key],'Roční teplo zdrojů neodpovídá hodinám zásobníku.')
    for h in rows:
        balance([float(h['accepted_solar_kwh']),float(h.get(source_heat_key,0.)),-float(h['heating_kwh']),
            -float(h['dhw_kwh']),-float(h['store_loss_kwh']),-float(h['storage_change_kwh'])],
            'Solární hodinová bilance nemůže být nahrazena samotnou shodou ročního součtu.')
    balance([a['accepted_solar_kwh'],source_heat,-a['heating_kwh'],-a['dhw_kwh'],
        -a['store_loss_kwh'],-a['storage_change_kwh']],'Solární fyzická bilance není uzavřená.')
    stock = {}
    if shared:
        stock = _verify_integrated_storage_boundary(book,s.method_a_store)
    elif s.cold_start_boundary_basis is None:
        require(book['periodic_temperature_error_k']<1e-8,'Solární dokumentový zisk nemá periodickou stavovou hranici.')
    else:
        require(book.get('storage_state_boundary')=='cold_start_no_integrated_heater'
            and book.get('periodic_temperature_error_k') is None,
            'Doložený studený start vyžaduje vlastní neperiodickou stavovou hranici.')
        initial = [s.cold_water_c] * len(s.store.layer_volume_fractions)
        final = rows[-1]['layer_temperatures_c']
        require(book['initial_layer_temperatures_c']==initial and book['final_layer_temperatures_c']==final
            and len(final)==len(initial), 'Počáteční nebo konečný stav vrstev neodpovídá doloženému studenému startu.')
        capacities = [s.store.volume_l * fraction * .00116 for fraction in s.store.layer_volume_fractions]
        previous = 0.
        for hour, row in enumerate(rows, 1):
            layers = row['layer_temperatures_c']
            require(row['hour_of_year'] == hour and len(layers) == len(capacities),
                    f'Solární zásobník nemá úplnou osu stavů vrstev v hodině {hour}.')
            stored = row['stored_energy_kwh']
            expected = math.fsum(capacity * (temperature - s.cold_water_c)
                                 for capacity, temperature in zip(capacities, layers, strict=True))
            close(stored, expected, f'Zásoba solárního tepla neodpovídá teplotám vrstev v hodině {hour}.')
            close(stored, previous + row['storage_change_kwh'],
                  f'Změna zásoby solárního tepla nenavazuje na předchozí hodinu {hour}.')
            previous = stored
        stored_delta = math.fsum(f*(t-s.cold_water_c) for f,t in zip(s.store.layer_volume_fractions,final))
        close(a['storage_change_kwh'], stored_delta*s.store.volume_l*.00116,
              'Změna zásoby od studeného startu neodpovídá konečným teplotám vrstev.')
    used=(a['accepted_solar_kwh'] if r.gain_boundary=='method3_store_inlet'
          else a['heating_kwh']+a['dhw_kwh'])
    credited=math.fsum(systems['carrier_end_uses_kwh'].get('onsite_solar_thermal',{}).values())
    close(credited,a['accepted_solar_kwh'] if shared else a['heating_kwh']+a['dhw_kwh'],
          'Solární vykazování neodpovídá aktuální energonositelové knize.')
    return dict(present=True,system_id='solar_thermal',collector_type=r.collector_type,
        collector_count=r.collector_count,total_aperture_area_m2=r.total_aperture_area_m2,
        coefficient_reference_area=r.coefficient_reference_area,coefficient_reference_area_m2=s.collector.area_m2,
        store_volume_l=s.store.volume_l,services=[k for k,enabled in [('heating',s.serve_heating),('dhw',s.serve_dhw)] if enabled],
        annual_total_collector_gain_kwh=a['collector_kwh'],annual_reported_used_gain_kwh=used,
        specific_reported_used_gain_kwh_m2=used/r.total_aperture_area_m2,
        annual_accepted_store_heat_kwh=a['accepted_solar_kwh'],annual_book_credited_heat_kwh=credited,
        gain_boundary=r.gain_boundary,
        storage_state_boundary=book.get('storage_state_boundary','periodic'),
        annual_storage_change_kwh=a['storage_change_kwh'],**stock,**pump_audit,
        gain_boundary_description=('Přijaté teplo kolektorového okruhu na vstupu do zásobníku; výstup metody3 podle ČSN EN15316-4-3 §6.1.3.1 tabulky14. Obsahuje následné ztráty zásobníku; není solárním podílem odběru smíšené vody.'
            if r.gain_boundary=='method3_store_inlet' else
            'Výstup výhradně solárního zásobníku do obsluhovaných potřeb; bez jeho akumulačních ztrát a bez externího dohřevu.'),
        source_basis=r.source_basis.model_dump(mode='json'),gain_boundary_basis=r.gain_boundary_basis.model_dump(mode='json'),
        input_sha256=digest(book['input']),gain_reporting_is_explicit_boundary=True,
        mixed_tank_total_withdrawal_not_reported_as_solar=shared,
        calculation_methods_accepted=False,can_issue=False)


def _ordinary_dhw_sources(hot,systems,equipment,required,owners,source_id):
    dispatch=systems.get('dhw_source_dispatch')
    if dispatch is not None:
        sources=[]
        for row in dispatch['sources']:
            ident=row['id']
            item=next((e for e in equipment if 'dhw' in e['services']
                       and (e.get('source_id')==ident or e['binding_id'].endswith('/'+ident))),None)
            if item is None:
                require(all(abs(row[key])<=1e-8 for key in ('useful_output_kwh','carrier_input_kwh','auxiliary_kwh')),
                    'Zdroj mimo soustavu TV vykazuje vlastní výrobu nebo spotřebu.')
                continue
            sources.append(dict(source_id=ident,kind=row['kind'],carrier=row['carrier'],
                nominal_thermal_output_kw=item['nominal_output_kw'],annual_carrier_input_kwh=row['carrier_input_kwh'],
                thermal_outlet_kwh=row['useful_output_kwh'],generation_efficiency=row['performance'],
                generator_need_coverage_percent=None))
        close(math.fsum(row['thermal_outlet_kwh'] for row in sources),required,
              'Výstup zdrojů neodpovídá skutečnému požadavku této přípravy TV.')
        return sources
    from .penb_assessment_models import Generator

    declared=Generator.model_validate(hot['generator'])
    item=next(e for e in equipment if 'dhw' in e['services'])
    fuel=math.fsum(systems['zones'][zid]['dhw_generator_input_kwh'] for zid in owners)
    factor=(declared.seasonal_heat_pump.dhw.factor() if declared.seasonal_heat_pump is not None
            else declared.performance)
    expected=required/factor
    if declared.kind=='boiler':
        import numpy as np
        from .penb_fuel_basis import to_net
        value,_=to_net(np.array([expected]),declared.fuel_energy_basis,declared.fuel_hhv_lhv_ratio)
        expected=float(value[0])
    close(fuel,expected,'Palivo neodpovídá doložené účinnosti a požadovanému teplu přípravy TV.')
    return [dict(source_id=source_id,kind=declared.kind,carrier=declared.carrier,
        nominal_thermal_output_kw=item['nominal_output_kw'],annual_carrier_input_kwh=fuel,
        thermal_outlet_kwh=required,generation_efficiency=required/fuel if fuel else factor,
        generator_need_coverage_percent=None)]


def _shared_scope_book(cfg,systems,operands,owners,*,tank_loss,pipe_loss):
    from .penb_assessment_models import Assessment
    from .penb_fitout_heat_water import shared_dhw_handoff

    hot=cfg['hot_water']
    scope=hot['shared_detailed_scope']
    book=systems.get('shared_detailed_dhw') or {}
    by_zone=book.get('by_zone',{})
    require(book.get('handoff')==shared_dhw_handoff(Assessment.model_validate(cfg))
        and book.get('reference_circulation_auxiliary') is None
        and owners==set(scope['existing_zone_ids']) | set(scope['future_zone_ids'])
        and by_zone.keys()==owners,
        'Část G nepřevzala společnou soustavu TV s doloženými skupinami odběru.')
    for zid,row in by_zone.items():
        litres=math.fsum(year(operands['zones'][zid]['dhw_l'],'DHW_l'))
        close(row['draw_l'],litres,'Objem společné TV v zóně neodpovídá odběru.')
        close(row['useful_need_kwh'],litres*4.18*(hot['hot_c']-hot['cold_c'])/3600,
              'Užitečné teplo společné TV v zóně neodpovídá odběru.')
    recovery=scope.get('aggregate_recovery') or {}
    recipient=recovery.get('storage_zone_id')
    storage={recipient:tank_loss*recovery['storage_recoverable_fraction']} if recipient else {}
    pipe={zid:pipe_loss*fraction for zid,fraction in recovery.get('pipe_recoverable_fractions_by_zone',{}).items()} if pipe_loss is not None else {}
    recorded=book.get('aggregate_recovery_kwh_by_zone',{})
    for port,expected in (('storage',storage),('pipe',pipe)):
        observed=recorded.get(port,{})
        require(observed.keys()==expected.keys(),'Vratné teplo společné TV má jiné fyzické příjemce.')
        for zid,kwh in expected.items():
            close(observed[zid],kwh,'Vratné teplo společné TV nesouhlasí se ztrátou a jejím doloženým podílem.')
    return dict(documented_shared_scope=scope,demand_by_zone=by_zone,aggregate_recovery_kwh_by_zone=recorded),math.fsum(
        (*storage.values(),*pipe.values()))


def shared_dhw(configuration,case,operands,equipment,declared_efficiency=None):
    """One actual tank, original taps and every real input heat source.

    Distribution ratio uses thermal inputs before losses; fuel, pump AC and
    PV credits are not its denominator. Solar stays in its own legal G table.
    """
    cfg=configuration;hot=cfg['hot_water'];systems=case['systems'];book=systems['solar_thermal']
    s=System.model_validate(book['input']);p=s.method_a_store
    connections=s.project_connections
    future={zid:systems['fitout_heat_water_by_zone'][zid]['dhw']
            for zid,ports in book.get('future_service_ports',{}).items() if 'dhw' in ports}
    selected=connections.dhw if connections is not None else list(operands['zones'])
    ordinary=set(selected)-future.keys()
    require(p is not None and (hot['enabled'] or not ordinary) and (not ordinary or hot['storage_l']==0),
        'Vyžadován jediný fyzický MethodA zásobník, bez duplicitního agregátu.')
    combined=s.serve_heating
    if combined:
        from .penb_document import SourcedReportingValue
        require(declared_efficiency is not None and book.get('shared_service_carrier_allocation_resolved') is True,
            'Společný zásobník H/TV vyžaduje doloženou účinnost distribuce a akumulace TV a vypočtené rozdělení vstupů.')
        declared_efficiency=SourcedReportingValue.model_validate(declared_efficiency)
        require(declared_efficiency.value>0,'Doložená účinnost TV musí být kladná.')
        from .penb_solar_shared_store import require_project_attribution
        require_project_attribution(s,8760)
    detailed=bool(ordinary and cfg.get('dhw_distribution') is not None)
    require(not detailed or p.separate_circulation_basis is not None,
        'Podrobný rozvod ve výkazu vyžaduje samostatný cirkulační port zásobníku.')
    require(operands['configuration_sha256']==digest(cfg) and operands['payload_sha256']==digest(operands['zones']),
        'Vykazovací odběry TV neodpovídají aktuální konfiguraci.')
    require(operands['hot_water']=={k:hot[k] for k in ('enabled','hot_c','cold_c')},'Změněné teploty skutečného odběru TV.')
    require(set(operands['zones'])==set(cfg['zones']),'Chybné zóny odběru TV.')
    if ordinary:
        require((hot['hot_c'],hot['cold_c'])==(s.hot_water_c,s.cold_water_c),
            'Skutečný odběr TV vyžaduje stejné teploty jako fyzický zásobník.')
    if connections is not None:
        from .penb_future_fitout import raw_reference
        require(set(future)=={zid for zid in selected if raw_reference(cfg['zones'][zid],'dhw')},
            'Chybí doložený budoucí odběr tohoto zásobníku.')
    litres=math.fsum(math.fsum(year(operands['zones'][zid]['dhw_l'],'DHW_l')) for zid in selected)
    useful=litres*4.18*(s.hot_water_c-s.cold_water_c)/3600
    close(useful,book['original_useful_DHW_kwh'],'Původní užitečná potřeba TV změněna.')
    rows=book['hourly'];require(len(rows)==8760,'Chybí skutečná roční osa zásobníku.')
    a=book['annual'];sources=[];heating_sources=[];source_heat=0.
    interval_heat=[0.]*len(rows)
    interval_parallel_charge=[0.]*len(rows)
    for h in p.layout.heaters_in_priority_order:
        sid=h.physical_source_id
        conversion=(p.source_conversions or {}).get(sid)
        profile=p.heat_pump_profiles.get(sid)
        if profile is not None:
            items=[r['source_carrier_accounting'][sid] for r in rows]
            require(all(item['carrier']=='electricity' for item in items),'Dohřev TČ musí být elektrický.')
            values=year([item['carrier_input_kwh'] for item in items],sid)
            outputs=year([item['thermal_output_kwh'] for item in items],sid+' useful heat')
            for i,(electricity,output,item) in enumerate(zip(values,outputs,items)):
                close(electricity+item['environment_kwh'],output+item['generation_loss_kwh'],
                      'Bilance dohřevu TČ solárního zásobníku se neuzavírá.')
                if i+1 in profile.scheduled_steps:
                    from .penb_solar_shared_store import solar_heat_pump_steps
                    portions=p.interval_schedules[i+1].portions
                    points=solar_heat_pump_steps(profile,i)
                    limit=math.fsum(min(h.thermal_power_kw,point.full_load_output_kw)*portion.duration_fraction
                        for (point,_),portion in zip(points,portions,strict=True) if point.powered)
                else:
                    limit=min(h.thermal_power_kw,profile.at(i).full_load_output_kw)
                require(output<=limit*p.available_fractions_hourly[sid][i]+1e-10,
                        'Tepelný výstup překračuje hodinovou výkonovou mapu TČ.')
            carrier='electricity';efficiency=None;kind='heat_pump'
        elif conversion is None:
            values=year([r['heater_electricity_kwh_by_source'][sid] for r in rows],sid)
            carrier='electricity_AC';efficiency=1.;kind='electrical_immersion_shared_solar_store'
        else:
            items=[r['source_carrier_accounting'][sid] for r in rows]
            require(all(item['carrier']==conversion.carrier for item in items),'Změněný energonositel dohřevu.')
            values=year([item['carrier_input_kwh'] for item in items],sid)
            carrier=conversion.carrier;efficiency=conversion.efficiency_to_store_ports;kind='declared_shared_store_source'
        if profile is None:
            outputs=[v*efficiency for v in values]
        require(all(v<=h.thermal_power_kw*f+1e-10 for v,f in zip(outputs,p.available_fractions_hourly[sid])),
            'Hodinové teplo dohřevu překročilo jeho vlastní skutečně dostupný výkon.')
        interval_heat=[x+y for x,y in zip(interval_heat,outputs)]
        source_heat+=math.fsum(outputs)
        common=dict(source_id=sid,kind=kind,carrier=carrier,nominal_thermal_output_kw=h.thermal_power_kw,
            generation_efficiency=efficiency,source_basis=h.source_basis.model_dump(mode='json'),
            generator_need_coverage_percent=None)
        if combined and p.parallel_source_control is not None:
            h_values=year([item['carrier_input_by_service_kwh']['heating'] for item in items],sid+' heating')
            w_values=year([item['carrier_input_by_service_kwh']['dhw'] for item in items],sid+' DHW')
            control=p.parallel_source_control
            for i,(total,h_input,w_input,item) in enumerate(zip(values,h_values,w_values,items)):
                close(total,h_input+w_input,'Nesouhlasí rozdělení paralelního vstupu zdroje.')
                h_charge=control.heating_charge_kwh_hourly[i]
                w_charge=control.dhw_charge_kwh_hourly[i]
                ratio=h_charge/(h_charge+w_charge) if h_charge+w_charge else 0.
                charge_input=item['unassigned_storage_charge']['carrier_input_kwh']
                close(total,charge_input+item['direct_dhw']['carrier_input_kwh'],
                      'Nesouhlasí přímý a akumulační vstup paralelního zdroje.')
                interval_parallel_charge[i]+=charge_input*efficiency
                close(h_input,charge_input*ratio,
                      'Nesouhlasí podíl paralelního vstupu podle výstupů uzlu.')
            q=math.fsum(h_values)
            heating_sources.append(dict(common,annual_carrier_input_kwh=q,thermal_outlet_kwh=q*efficiency))
            values=w_values
        elif combined:
            modes=p.alternate_source_control.service_by_source_hourly[sid]
            require(all(item['controlled_service']==mode and (mode!='off' or value==0)
                        for item,mode,value in zip(items,modes,values)),
                    'Nesouhlasí režim zdroje pro společnou soustavu H/TV.')
            inputs_by_use={use:[] for use in ('heating','dhw')}
            heat_by_use={use:[] for use in ('heating','dhw')}
            for i,(item,mode,value,output) in enumerate(zip(items,modes,values,outputs),1):
                if mode=='switching':
                    declared=profile.scheduled_steps[i]
                    steps=item['heat_pump_subintervals']
                    require([(step['step_index'],step['service']) for step in steps]==[
                        (j,point.service) for j,point in enumerate(declared,1) if point.service!='off'],
                        'Nesouhlasí skutečné úseky přepnutí TČ.')
                    for field in ('carrier_input_kwh','thermal_output_kwh','environment_kwh','generation_loss_kwh'):
                        close(item[field],math.fsum(step[field] for step in steps),'Nesouhlasí součet dílčích vstupů TČ.')
                        for use in inputs_by_use:
                            close(item['inputs_by_service'][use][field],
                                math.fsum(step[field] for step in steps if step['service']==use),
                                'Nesouhlasí rozdělení dílčích vstupů TČ mezi služby.')
                    for use in inputs_by_use:
                        inputs_by_use[use].append(item['inputs_by_service'][use]['carrier_input_kwh'])
                        heat_by_use[use].append(item['inputs_by_service'][use]['thermal_output_kwh'])
                elif mode!='off':
                    inputs_by_use[mode].append(value)
                    heat_by_use[mode].append(output)
            if inputs_by_use['heating']:
                q=math.fsum(inputs_by_use['heating'])
                heat=math.fsum(heat_by_use['heating'])
                heating_sources.append(dict(common,annual_carrier_input_kwh=q,thermal_outlet_kwh=heat)
                    | ({'generation_efficiency':heat/q if q else None} if profile is not None else {}))
            values,outputs=inputs_by_use['dhw'],heat_by_use['dhw']
            if not values:continue
        q=math.fsum(values)
        heat=math.fsum(outputs) if profile is not None else q*efficiency
        sources.append(dict(common,annual_carrier_input_kwh=q,thermal_outlet_kwh=heat)
            | ({'generation_efficiency':heat/q if q else None} if profile is not None else {}))
    source_heat_key='source_heat_kwh' if p.source_conversions is not None else 'resistance_input_kwh'
    recorded_heat=year([row[source_heat_key] for row in rows],'heat at physical storage ports')
    for recorded,q in zip(recorded_heat,interval_heat,strict=True):
        close(recorded,q,'Nesouhlasí hodinové teplo dohřevu v evidenci zdrojů.')
    if p.parallel_source_control is not None:
        control=p.parallel_source_control
        for actual,h_charge,w_charge in zip(interval_parallel_charge,control.heating_charge_kwh_hourly,control.dhw_charge_kwh_hourly):
            close(actual,h_charge+w_charge,'Nesouhlasí paralelní tepelný výstup uzlu.')
    solar_in=math.fsum(year([r['accepted_solar_kwh'] for r in rows],'actual_solar'))
    out=math.fsum(year([r['dhw_kwh'] for r in rows],'actual_draw'))
    loss=math.fsum(year([r['store_loss_kwh'] for r in rows],'actual_signed_loss',signed=True))
    delta=math.fsum(year([r['storage_change_kwh'] for r in rows],'actual_stock',signed=True))
    ambient=math.fsum(year([r['ambient_heat_gain_kwh'] for r in rows],'actual_room_absorption'))
    for key,value in [('accepted_solar_kwh',solar_in),(source_heat_key,source_heat),('dhw_kwh',out),('store_loss_kwh',loss),('storage_change_kwh',delta)]:
        close(a[key],value,'Roční zásobníkový port změněn: '+key)
    heating=math.fsum(year([r['heating_kwh'] for r in rows],'actual_heating'))
    close(a['heating_kwh'],heating,'Roční výstup vytápění neodpovídá hodinám.')
    if combined:
        close(book['original_H_generator_need_kwh']-book['residual_H_generator_need_kwh'],heating,
            'Původní potřeba vytápění neodpovídá výstupu zásobníku a zbývající potřebě záložního zdroje.')
    balance([solar_in,source_heat,-out,-heating,-loss,-delta],'Společný zásobník má chybnou tepelnou bilanci.')
    stock = _verify_integrated_storage_boundary(book,p)
    pipe=systems['dhw_aggregate_loss_audit']['annual_pipe_loss_kwh'] if ordinary else 0.
    if detailed:
        flows=systems['dhw_distribution']['annual_flows_kwh']
        close(flows['downstream_heat_kwh'],useful,'Podrobný rozvod nepoužil skutečnou potřebu TV.')
        net_loop=math.fsum([flows['circulation_active_loss_kwh'],flows['circulation_off_loss_kwh'],
                            -flows['auxiliary_to_water_kwh']])
        pipe=net_loop+flows['stub_loss_kwh']
        close(flows['generator_required_kwh'],useful+pipe,'Nesouhlasí potřeba zdroje podrobného rozvodu.')
        circulation=math.fsum(year([row['circulation_kwh'] for row in rows],'actual_circulation'))
        close(circulation,a['circulation_kwh'],'Roční cirkulace neodpovídá hodinám.')
        close(circulation,net_loop,'Cirkulace neodpovídá čisté potřebě podrobného rozvodu.')
    pipe+=math.fsum(row['indoor_pipe_loss_kwh'] for row in future.values())
    if ordinary:
        close(systems['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'],0.,'Duplicitní agregátní ztráta zásobníku.')
    scope_fields={}
    if (scope := hot.get('shared_detailed_scope')) is not None:
        binding=scope.get('solar_store')
        require(binding is not None and not future and binding['physical_store_id']==p.layout.store.physical_store_id
            and math.isclose(binding['volume_l'],s.store.volume_l,abs_tol=1e-8,rel_tol=0.),
            'Vykázaný solární zásobník neodpovídá doložené společné TV.')
        scope_fields,_=_shared_scope_book(cfg,systems,operands,ordinary,tank_loss=0.,
            pipe_loss=None if detailed else pipe)
    residual=book['residual_DHW_generator_need_kwh']
    close(out+residual,useful+pipe,'Původní TV a rozvod nejsou kryty skutečnými tepelnými porty.')
    for zid,entry in sorted(future.items()):
        port=book['future_service_ports'][zid]['dhw']
        close(entry['tank_loss_kwh'],0.,'Budoucí odběr znovu započetl fyzický zásobník.')
        close(entry['useful_need_kwh']+entry['indoor_pipe_loss_kwh'],port['required_kwh'],
              'Budoucí odběr musí předat užitečné teplo i ztrátu rozvodu.')
        close(port['integrated_store_output_kwh']+port['backup_output_kwh'],port['required_kwh'],
              'Výstup společného zásobníku a záloha neuzavírají budoucí odběr.')
        close(entry['generator_input_kwh']*entry['generation_efficiency'],port['backup_output_kwh'],
              'Energie externí zálohy budoucího odběru neodpovídá její účinnosti.')
        sources.append(dict(source_id='fitout:'+zid,kind='assessed_fitout_reference',carrier=entry['carrier'],
            nominal_thermal_output_kw=None,annual_carrier_input_kwh=entry['generator_input_kwh'],
            thermal_outlet_kwh=port['backup_output_kwh'],generation_efficiency=entry['generation_efficiency'],
            generator_need_coverage_percent=None,source_basis=entry['source_basis']))
    future_backup=math.fsum(row['external_backup_output_kwh'] for row in future.values())
    ordinary_sources=[]
    if ordinary:
        ordinary_sources=_ordinary_dhw_sources(hot,systems,equipment,residual-future_backup,ordinary,'downstream_DHW_backup')
        sources.extend(ordinary_sources)
    else:
        balance([residual,-future_backup],'Chybí skutečný vlastník zbytkového požadavku TV.')
    store_id=p.layout.store.physical_store_id
    coverage=[]
    residential=(systems.get('fitout_shared_ahu_heating_plant') or {}).get('residential_dhw_coverage') or {}
    if (mixed:=residential.get('integrated_store')) is not None:
        require(mixed['physical_store_id']==store_id and mixed['thermal_output_by_zone_kwh'].keys()==ordinary,
            'Rozdělení užitečné TV patří k jiným fyzickým odběrům.')
        useful_from_store=mixed['useful_heat_kwh']
        for source in ordinary_sources:
            sid=source['source_id']
            entry=residential['sources'][sid]
            close(entry['generator_output_kwh'],source['thermal_outlet_kwh'],'Nesouhlasí výstup navazujícího dohřevu TV.')
            close(entry['generator_input_kwh'],source['annual_carrier_input_kwh'],'Nesouhlasí vstup navazujícího dohřevu TV.')
            coverage.append(dict(source_id=sid,scope='external_backup',useful_need_kwh=entry['useful_heat_kwh']))
        for zid,entry in sorted(future.items()):
            port=book['future_service_ports'][zid]['dhw']
            store_useful=port['integrated_store_useful_dhw_kwh']
            useful_need=entry['useful_need_kwh']
            require(0.<=store_useful<=min(useful_need,port['integrated_store_output_kwh'])+1e-8
                and useful_need-store_useful<=port['backup_output_kwh']+1e-8,
                'Užitečná dodávka a dohřev neodpovídají fyzickému odběru budoucí TV.')
            useful_from_store+=store_useful
            coverage.append(dict(source_id='fitout:'+zid,scope='external_backup',useful_need_kwh=max(0.,useful_need-store_useful)))
        coverage.insert(0,dict(source_id=store_id,scope='mixed_store_outlet',useful_need_kwh=useful_from_store))
        close(math.fsum(row['useful_need_kwh'] for row in coverage),useful,'Užitečné pokrytí TV neuzavírá odběr.')
        for row in coverage:
            row['coverage_percent']=100.*row['useful_need_kwh']/useful if useful else None
    thermal_input=solar_in+source_heat+residual
    balance([thermal_input,-useful,-pipe,-heating,-loss,-delta],'Úplná tepelná soustava není uzavřená.')
    eta=useful/thermal_input if thermal_input else None
    efficiency_evidence=None
    explanation='Poměr užitečné potřeby TV k tepelným vstupům kolektoru, dohřevu a záložních zdrojů. Změna zásoby i tepelná výměna s okolím jsou samostatné porty.'
    denominator_label='Teplo kolektorů, dohřevu a záložních zdrojů'
    if combined:
        efficiency_evidence=declared_efficiency.model_dump(mode='json')
        eta=declared_efficiency.value
        thermal_input=useful/eta
        require(math.isfinite(thermal_input),'Doložená účinnost TV vede k nekonečnému tepelnému jmenovateli.')
        denominator_label='Vykazovací tepelný vstup TV odvozený z doložené účinnosti'
        explanation='Účinnost distribuce a akumulace TV je převzatá z doloženého podkladu. Společné ztráty a výměna s okolím jsou vykázány za celý zásobník H/TV.'
    system_id=store_id
    for row in sources+heating_sources:row['system_id']=system_id
    return dict(system_id=system_id,common_need_summary=dict(system_id=system_id,zone_ids=sorted(selected),
        actual_DHW_volume_m3=litres/1000,useful_need_heat_kwh=useful,
        distribution_storage_efficiency=eta,distribution_storage_percent=eta*100 if eta is not None else None,
        need_coverage_percent=100. if useful else None),generation_sources=sources,
        **(dict(heating_generation_sources=heating_sources) if combined else {}),
        **(dict(future_service_ports=book['future_service_ports']) if future else {}),
        **(dict(useful_need_coverage=coverage) if coverage else {}),
        physical_store_volume_l=float(p.layout.store.volumes().sum()),**stock,**scope_fields,
        heat_ports=dict(useful_actual_tap_heat_kwh=useful,solar_heat_to_store_kwh=solar_in,
            room_heat_absorbed_by_water_kwh=ambient,periodic_enthalpy_change_kwh=delta,
            store_signed_loss_kwh=loss,distribution_pipe_loss_kwh=pipe),
        heat_port_numerator_kwh=useful,heat_port_denominator_kwh=thermal_input,
        signed_room_heat_transfer_kwh=loss,periodic_enthalpy_change_kwh=delta,
        denominator_label=denominator_label,
        room_exchange_label='NET tepelná výměna fyzického zásobníku s okolím',
        reporting_explanation=explanation,reported_efficiency_evidence=efficiency_evidence,
        normative_DHW_eta_verified=False,solar_reported_separately_in_G=True,
        calculation_methods_accepted=False,can_issue=False)


def independent_dhw_sections(cfg,case,operands,equipment,connected):
    """Report documented ordinary and independent future DHW boundaries."""
    from .penb_future_fitout import raw_reference

    systems=case['systems'];hot=cfg['hot_water']
    future={zid:design['dhw_design'] for zid,zone in cfg['zones'].items()
            if (design:=raw_reference(zone,'dhw'))}
    separate=[]
    shared_scope=hot.get('shared_detailed_scope')

    def add(ident,owners,volume,litres,useful,pipe,tank,recovered,sources,*,stock=0.,ambient_gain=0.,network=None):
        needed=useful+pipe+tank+stock
        close(math.fsum(row['thermal_outlet_kwh'] for row in sources),needed,
              'Nezávislá příprava TV neuzavírá odběr a vlastní ztráty.')
        eta=useful/needed if needed else None
        separate.append(dict(system_id=ident,common_need_summary=dict(system_id=ident,zone_ids=sorted(owners),
            actual_DHW_volume_m3=litres/1000,useful_need_heat_kwh=useful,
            distribution_storage_efficiency=eta,distribution_storage_percent=100*eta if eta is not None else None,
            need_coverage_percent=100. if useful else None),
            generation_sources=[dict(row,system_id=ident) for row in sources],
            physical_store_volume_l=volume,heat_ports=dict(useful_actual_tap_heat_kwh=useful,
                distribution_pipe_loss_kwh=pipe,store_signed_loss_kwh=tank,room_heat_absorbed_by_water_kwh=ambient_gain,
                **(dict(detailed_distribution=network) if network is not None else {})),
            heat_port_numerator_kwh=useful,heat_port_denominator_kwh=needed,
            signed_room_heat_transfer_kwh=recovered,periodic_enthalpy_change_kwh=stock,
            room_exchange_label='Vratné teplo rozvodu a zásobníku do zón',
            denominator_label='Teplo dodané zdroji nezávislé soustavy',
            reporting_explanation='Samostatná příprava TV s vlastním odběrem a ztrátami. Pokrytí se vztahuje k uvedeným zónám.',
            normative_DHW_eta_verified=False,calculation_methods_accepted=False,can_issue=False))

    ordinary=set(cfg['zones'])-future.keys() if hot['enabled'] else set()
    if ordinary-connected:
        require(not (ordinary & connected),'Stávající soustava TV potřebuje vlastní úplnou skupinu odběrů.')
        litres=math.fsum(math.fsum(year(operands['zones'][zid]['dhw_l'],'DHW_l')) for zid in sorted(ordinary))
        useful=litres*4.18*(hot['hot_c']-hot['cold_c'])/3600
        losses=systems['dhw_aggregate_loss_audit']
        pipe=losses['annual_pipe_loss_kwh'];tank=losses['annual_tank_loss_kwh']
        network=systems.get('dhw_distribution')
        layered=systems.get('stratified_dhw_store')
        if shared_scope is None and (network is not None or layered is not None):
            scope=hot.get('independent_scope') or {}
            require(set(scope.get('zone_ids',[]))==ordinary,
                'Vykázaný podrobný rozvod nebo zásobník TV vyžaduje doložené samostatné zóny.')
        if shared_scope is None:
            recovered=tank*hot['recoverable_loss_fraction']
        else:
            scope_fields,recovered=_shared_scope_book(cfg,systems,operands,ordinary,tank_loss=tank,pipe_loss=pipe)
        flows=None
        if network is not None:
            flows=network['annual_flows_kwh']
            close(flows['downstream_heat_kwh'],useful+tank,'Podrobný rozvod přebírá jiný odběr nebo zásobník TV.')
            pipe=flows['pipe_loss_kwh']-flows['auxiliary_to_water_kwh']
            close(flows['generator_required_kwh'],useful+tank+pipe,'Podrobný rozvod má neuzavřený tepelný vstup.')
            recovered+=flows['recoverable_to_room_kwh']
        elif shared_scope is None:
            recovered+=pipe*hot['recoverable_loss_fraction']
        if layered is None:
            sources=_ordinary_dhw_sources(hot,systems,equipment,useful+pipe+tank,ordinary,'ordinary_DHW')
            add('ordinary_DHW',ordinary,hot['storage_l'],litres,useful,pipe,tank,recovered,sources,network=flows)
        else:
            totals=layered['totals']
            close(tank,0.,'Podrobný zásobník TV má navíc započtenou souhrnnou stálou ztrátu.')
            close(totals['dhw_output_kwh']+totals['circulation_output_kwh'],useful+pipe,
                'Podrobný zásobník TV nepokrývá vlastní odběr a ztráty rozvodu.')
            close(totals['dhw_shortfall_kwh'],0.,'Samostatná TV nemá pokryté odběry.')
            stock=layered['closing_storage_kwh']-layered['opening_storage_kwh']
            close(stock,totals['stored_energy_change_kwh'],'Změna tepla ve vrstveném zásobníku není uzavřená.')
            equipment_by_id={row['source_id']:row for row in equipment if row['branch']=='stratified_dhw_store'}
            source_book=layered['source_carrier_accounting']
            require(equipment_by_id.keys()==source_book.keys(),'Chybí fyzické zdroje podrobného zásobníku TV.')
            sources=[]
            for sid,row in source_book.items():
                equip=equipment_by_id[sid]
                require(equip['carrier']==row['carrier'],'Energonositel samostatného zásobníku TV nesouhlasí.')
                heat=layered['source_heat_totals_kwh'][sid]
                fuel=row['carrier_input_kwh']
                sources.append(dict(source_id=sid,kind=equip['kind'],carrier=row['carrier'],
                    nominal_thermal_output_kw=equip['nominal_output_kw'],annual_carrier_input_kwh=fuel,
                    thermal_outlet_kwh=heat,generation_efficiency=heat/fuel if fuel else None,
                    generator_need_coverage_percent=None))
            ident=cfg['stratified_dhw_store']['layout']['store']['physical_store_id']
            add(ident,ordinary,hot['storage_l'],litres,useful,pipe,totals['signed_loss_kwh'],recovered,sources,
                stock=stock,ambient_gain=totals['ambient_heat_gain_kwh'],network=flows)
        if shared_scope is not None:
            separate[-1].update(scope_fields)
            separate[-1]['reporting_explanation']='Jedna doložená soustava TV pro stávající i budoucí odběry. Ztráty a vstupy se vykazují jednou za celý fyzický systém.'
    groups={}
    for zid in sorted(future.keys()-connected):
        design=future[zid];shared=design.get('shared_storage')
        ident='fitout_DHW_group:'+shared['id'] if shared else 'fitout_DHW_zone:'+zid
        groups.setdefault(ident,[]).append(zid)
    for ident,owners in groups.items():
        rows=[systems['fitout_heat_water_by_zone'][zid]['dhw'] for zid in owners]
        sources=[dict(source_id='fitout:'+zid,kind='assessed_fitout_reference',carrier=row['carrier'],
            nominal_thermal_output_kw=None,annual_carrier_input_kwh=row['generator_input_kwh'],
            thermal_outlet_kwh=row['generator_input_kwh']*row['generation_efficiency'],
            generation_efficiency=row['generation_efficiency'],generator_need_coverage_percent=None)
            for zid,row in zip(owners,rows,strict=True)]
        recovered=math.fsum(row['recoverable_gain_kwh']+
            row.get('shared_storage',{}).get('recoverable_tank_gain_kwh',0.) for row in rows)
        add(ident,owners,future[owners[0]]['storage_l'],
            *(math.fsum(row[key] for row in rows) for key in ('draw_l','useful_need_kwh',
                'indoor_pipe_loss_kwh','tank_loss_kwh')),recovered,sources)
    return separate
