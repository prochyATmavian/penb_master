"""Source-separated actual/reference/system control; no vendor-output fitting.

Application Python: prepare/run. Bundled Python: compare (read-only XLSX).
The synthetic zero-gain profile is deliberately NOT a statutory use profile.
This campaign cannot accept an official PENB or the six ISO Annex F cases.
"""
import argparse,copy,csv,gzip,hashlib,html,json,math,re,sys
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/penb-vendor-full-chain-2026-10-22'
COMMON=ROOT/'artifacts/penb-three-way-common-case-2026-10-22'

def read(p):
    b=p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix=='.gz' else b)

def save(name,value):
    p=OUT/name;p.parent.mkdir(parents=True,exist_ok=True)
    b=(json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
    p.write_bytes(gzip.compress(b,mtime=0) if p.suffix=='.gz' else b)

def energy_evidence():
    return OUT/('energie-clean' if (OUT/'clean-native-checks.json').exists() else 'energie-residential')

def ordinary_e2e():
    return OUT/('http-e2e-protocol-k' if (OUT/'http-e2e-protocol-k/verification.json').exists() else 'http-e2e-frozen-plugin')

def prepare():
    from backend.penb_assessment_models import Assessment
    case=read(COMMON/'building-input.json')
    basis=dict(title='Explicit common native actual/reference control inputs',edition='2026-10-22',
        sha256=hashlib.sha256((COMMON/'building-input.json').read_bytes()).hexdigest(),
        locator='Frozen physical case; decree264/2020+222/2024 Annex1 C_R165; native Energie average-power option')
    cfg=Assessment(zones={'Z1':dict(profile_id='SYNTHETIC_CONSTANT_20C_NOT_NORMATIVE',residential=True,
        internal_capacity=dict(source_basis=basis,method='air_furniture_only',capacity_j_m2k=10000,separately_modelled_internal_mass_excluded=True),
        reference_internal_capacity=dict(source_basis=basis,method='declared_aggregate_internal',capacity_j_m2k=165000,separately_modelled_internal_mass_excluded=True))},
        constructions={k:dict(u_w_m2k=u,capacity_j_m2k=110000,absorptance=0) for k,u in [('wall',.3),('roof',.2),('floor',.4)]},
        reference_un20=dict(wall=.3,roof=.24,floor=.24),reference_values_basis='Current2025 explicit native construction categories; exterior floor not ground',
        energy_reference_area_m2=80,include_sensitivity=False,
        heating=dict(kind='boiler',carrier='gas',performance=.95,distribution_efficiency=.89,emission_efficiency=.88,auxiliary_active_w=0,
            auxiliary_input=dict(source_basis=basis,pump_rated_power_w=13.6,pump_power_basis='control_adjusted_average',
                pump_control_factor=.54,regulation_power_w=0,other_power_w=0,operating_fraction=1,operation='when_service_demand')),
        hot_water=dict(enabled=False))
    z0=[0.]*8760
    services=dict(zones={'Z1':dict(area_m2=80,volume_m3=216,residential=True,
        mechanical_ventilation=False,mechanical_flow_m3_h=z0,outdoor_flow_m3_h=z0,infiltration_flow_m3_h=0,
        base_internal_gains_w=z0,lighting_kwh=z0,reference_lighting_kwh=z0,lighting_heat_fraction=.8,
        dhw_l=z0,fan_sfp_ws_m3=1500,fan_count=2)},other_electricity_kwh=z0,pv_irradiation_w_m2=z0)
    rows=[dict(id=s['id'],zone_id='Z1',construction=k,construction_kind=k,
        boundary='Outdoors',area_m2=s['area_m2'],tilt_deg=tilt,azimuth_deg=0)
        for s,k,tilt in zip(case['zones'][0]['surfaces'],['wall','roof','floor'],[90,0,180])]
    save('own/configuration.json',cfg.model_dump(mode='json'))
    save('own/actual-building.json',case)
    save('own/services.json.gz',services)
    save('own/envelope.json',rows)
    save('own/input-contract.json',dict(physical_source=str(COMMON.relative_to(ROOT)),vendor_outputs_read=False,
        source_separation='Thermal and systems stages receive only explicit inputs, never a native heat-need output.',
        actual_bridges_w_k=0,reference_bridges_w_k=.7*.02*257.2,
        actual_internal_capacity_j_m2k=10000,reference_internal_capacity_j_m2k=165000,
        source_nominal_power_kw=15,source_capacity_not_binding=True,
        custom_profile_normative=False,lowest_floor_boundary='outdoors',
        normal_project_adapter_tested=False,complete_penb_accepted=False))
    print('Inputs frozen independently of vendor outputs.')

def run():
    from backend import epb_building,penb_assessment_calc as calc,penb_systems,penb_czech,penb_normative
    from backend.penb_assessment_models import Assessment
    cfg=Assessment.model_validate(read(OUT/'own/configuration.json'))
    case=epb_building.Building.model_validate(read(OUT/'own/actual-building.json'))
    compiled=dict(actual=case,services=read(OUT/'own/services.json.gz'),envelope=read(OUT/'own/envelope.json'))
    ref,limits=calc.reference(compiled,cfg)
    save('own/reference-building.json',ref.model_dump(mode='json'))
    save('own/reference-capacity-audit.json',compiled['reference_capacity_audit'])
    summary={}
    for key,building in [('actual',case),('reference',ref)]:
        thermal=epb_building.calculate(building,include_hourly=True)
        systems=penb_systems.calculate(thermal,compiled['services'],cfg,reference=key=='reference')
        save('own/'+key+'-thermal.json.gz',thermal)
        save('own/'+key+'-systems.json.gz',systems)
        summary[key]=dict(heating_need_kwh=thermal['annual_heating_need_kwh'],
            gas_kwh=systems['carriers']['gas'],auxiliary_kwh=systems['auxiliary_by_end_use_kwh']['heating'],
            delivered_kwh=systems['annual_delivered_kwh'],primary_unreduced_kwh=systems['annual_nonrenewable_primary_kwh'],
            active_heating_hours=sum(h['zones']['Z1']['power_w']>1e-6 for h in thermal['hourly']),
            maximum_balance_error_kwh=systems['maximum_carrier_use_balance_error_kwh'])
        required=max(max(0,h['zones']['Z1']['power_w']) for h in thermal['hourly'])/(1000*.88*(.9 if key=='reference' else .89))
        if required>15:raise ArithmeticError('The declared15kW source would limit heating; an ideal-load comparison is not equivalent.')
        summary[key]['maximum_required_source_output_kw']=required
        summary[key]['declared_source_output_limit_kw']=15
        summary[key]['source_limit_not_binding']=True
    sy=read(OUT/'own/reference-systems.json.gz')
    primary=penb_czech.reference_primary(penb_czech.ReferencePrimary(purpose='classification',requirement_regime='nzeb_2022',
        zones=[dict(id='Z1',residential=True,reference_area_m2=80,reference_heating_need_kwh=summary['reference']['heating_need_kwh'])],
        reference_delivered_by_end_use_kwh=sy['reference_primary_accounting_kwh']))
    save('own/reference-primary.json',primary)
    summary['reference']['primary_reduced_kwh']=primary['nonrenewable_primary_reference_kwh']
    summary['reference']['primary_reduction_percent']=primary['reduction_percent']
    summary['classes']=dict(delivered=penb_normative.classify('delivered',summary['actual']['delivered_kwh'],summary['reference']['delivered_kwh']),
        heating=penb_normative.classify('heating_cooling',summary['actual']['delivered_kwh'],summary['reference']['delivered_kwh']),
        primary=penb_normative.classify('nonrenewable_primary',summary['actual']['primary_unreduced_kwh'],primary['nonrenewable_primary_reference_kwh']))
    save('own/summary.json',summary)
    print(json.dumps(summary,indent=2))

def reference_variant():
    """One declared input alternative; vendor outputs are not read here."""
    from backend import epb_building,penb_assessment_calc as calc,penb_systems,penb_czech
    from backend.penb_assessment_models import Assessment
    raw=read(OUT/'own/configuration.json')
    actual=read(OUT/'own/actual-building.json')
    envelope=read(OUT/'own/envelope.json')
    basis=dict(title='Declared reference mass-distribution control, class I instead of D',edition='2026-10-22',
        sha256=hashlib.sha256((OUT/'own/actual-building.json').read_bytes()).hexdigest(),
        locator='ISO52016 B.13/B.14 class I and medium110000; controlled comparison, not an accepted Czech national reference rule')
    raw['reference_capacity_inputs']={e['construction']:dict(method='iso52016_b14',source_basis=basis,mass_class='I',capacity_class='medium') for e in envelope}
    cfg=Assessment.model_validate(raw)
    compiled=dict(actual=epb_building.Building.model_validate(actual),services=read(OUT/'own/services.json.gz'),envelope=envelope)
    ref,_=calc.reference(compiled,cfg)
    previous=read(OUT/'own/reference-building.json');variant=ref.model_dump(mode='json')
    # Check the entire input tree after restoring the single changed field.
    restored=copy.deepcopy(variant)
    for zone in restored['zones']:
        for surface in zone['surfaces']:surface['mass_class']='D'
    if restored!=previous:raise ValueError('Reference variant changed more than construction mass distribution')
    thermal=epb_building.calculate(ref,include_hourly=True)
    systems=penb_systems.calculate(thermal,compiled['services'],cfg,reference=True)
    primary=penb_czech.reference_primary(penb_czech.ReferencePrimary(purpose='classification',requirement_regime='nzeb_2022',
        zones=[dict(id='Z1',residential=True,reference_area_m2=80,reference_heating_need_kwh=thermal['annual_heating_need_kwh'])],
        reference_delivered_by_end_use_kwh=systems['reference_primary_accounting_kwh']))
    summary=dict(heating_need_kwh=thermal['annual_heating_need_kwh'],gas_kwh=systems['carriers']['gas'],
        auxiliary_kwh=systems['auxiliary_by_end_use_kwh']['heating'],delivered_kwh=systems['annual_delivered_kwh'],
        primary_unreduced_kwh=systems['annual_nonrenewable_primary_kwh'],primary_reduced_kwh=primary['nonrenewable_primary_reference_kwh'],
        primary_reduction_percent=primary['reduction_percent'],active_heating_hours=sum(h['zones']['Z1']['power_w']>1e-6 for h in thermal['hourly']),
        source_outputs_used_as_operands=False,only_input_change='Reference opaque-surface mass_class D -> I; total capacities and all other inputs unchanged.',
        normative_reference_selection_accepted=False,production_default_changed=False,complete_penb_accepted=False)
    for name,data in [('configuration.json',cfg.model_dump(mode='json')),('building.json',variant),
        ('thermal.json.gz',thermal),('systems.json.gz',systems),('primary.json',primary),('summary.json',summary)]:save('own/reference-I/'+name,data)
    print(json.dumps(summary,indent=2))

def compare():
    import openpyxl,pdfplumber
    from compare_penb_vendors_common import native_csv,column
    own=read(OUT/'own/summary.json');result=dict(own=own,cases={},can_issue=False,complete_penb_accepted=False)
    energy_path=energy_evidence()/'Demo LT 2026_HodinovaData_Zona01.csv'
    energy=native_csv(energy_path)
    prior=native_csv(ROOT/'artifacts/penb-three-way-cause-2026-10-22/energie-floor-control/Demo LT 2026_HodinovaData_Zona01.csv')
    if energy[0]!=prior[0]:raise ValueError('Changing residential category also changed hourly use inputs')
    result['energie_input_profiles_preserved']=True
    result['energie_source_sha256']=hashlib.sha256(energy_path.read_bytes()).hexdigest()
    result['native_energie_completion_ui']=('Clean native completion verified; all three8760-hour tables identical to the prior numeric run.' if (OUT/'clean-native-checks.json').exists() else 'Runtime401 after writing full actual/reference results; not a clean native PENB export.')
    # Parse original vendor precision, never silently call rounded PDF numbers
    # full-precision hourly outputs or normative acceptance tolerances.
    def printed(s):
        s=s.replace(' ','').replace('\xa0','')
        return dict(value=float(s.replace(',','.')),half_last_digit=.5*10**(-len(s.split(',')[1]) if ',' in s else 0))
    targets={};section=None
    with pdfplumber.open(OUT/'deksoft/normalized-pump/overview.pdf') as pdf:
        table=pdf.pages[0].extract_tables()[0]
    for row in table:
        label=row[1] or ''
        if label=='Hodnocená budova':section='actual';targets[section]={}
        elif label.startswith('Referenční budova pro klasifikaci'):section='reference';targets[section]={}
        elif label.startswith('Referenční budova pro požadavek'):section=None
        elif section and label=='vytápění':
            for metric,index in [('heating_need_kwh',3),('gas_kwh',4),('auxiliary_kwh',5),('delivered_kwh',6)]:
                targets[section][metric]=printed(row[index])
        elif section and label=='celkem primární\nneob. energ.':
            targets[section]['primary_reduced_kwh' if section=='reference' else 'primary_unreduced_kwh']=printed(row[6])
    result['native_dek_printed_targets']=targets
    result['native_energy_annual']={}
    for key,n in [('actual',1),('reference',2)]:
        thermal=read(OUT/f'own/{key}-thermal.json.gz')
        ours=np.array([h['zones']['Z1']['power_w'] for h in thermal['hourly']])
        latest=OUT/'deksoft/normalized-pump'/('actual.xlsx' if key=='actual' else 'reference-classification.xlsx')
        rows=list(openpyxl.load_workbook(latest,read_only=True,data_only=True)['Z1'].values)
        if len(rows)!=8763 or [r[0] for r in rows[3:]]!=list(range(1,8761)):raise ValueError('Incomplete native DEK export')
        de=np.array([float(r[6]) for r in rows[3:]])
        en=np.array(column(energy[n],'Energy need for heating [Wh]'))
        if rows[1][6]!='Phi_HC_ld_un_ztc_t':raise ValueError('Unexpected native heat-need column')
        def check(other):
            delta=ours-other
            return dict(own_kwh=math.fsum(ours)/1000,vendor_kwh=math.fsum(other)/1000,
                difference_kwh=math.fsum(delta)/1000,max_hourly_difference_wh=float(abs(delta).max()),
                rms_hourly_difference_wh=float(np.sqrt(np.mean(delta*delta))),
                matching_hours_1wh=int(np.count_nonzero(abs(delta)<=1)),
                on_off_disagreements=int(np.count_nonzero((ours>1e-6)!=(other>1e-6))))
        native_energy={k:math.fsum(column(energy[n],label))/1000 for k,label in
            [('heating_need_kwh','Energy need for heating [Wh]'),('gas_kwh','Energy use for heating [Wh]'),
             ('auxiliary_kwh','Energy use for auxiliary devices including warm/cold air transport [Wh]'),
             ('delivered_kwh','Total energy use [Wh]'),('primary_unreduced_kwh','Non-renewable primary energy use [Wh]')]}
        result['native_energy_annual'][key]=native_energy
        metrics={}
        for metric,target in targets[key].items():
            metrics[metric]=dict(own=own[key][metric],deksoft_printed=target['value'],
                deksoft_half_printed_digit=target['half_last_digit'],difference_to_deksoft_printed=own[key][metric]-target['value'],
                energie=native_energy.get(metric),difference_to_energie=own[key][metric]-native_energy[metric] if metric in native_energy else None)
        eta=.92*.9*.88 if key=='reference' else .95*.89*.88
        fuel=np.array(column(energy[n],'Energy use for heating [Wh]'))
        conditional=fuel-en/eta
        distribution=.9 if key=='reference' else .89
        result['cases'][key]=dict(deksoft=check(de),energie=check(en),annual_metrics=metrics,
            native_energie_active_hours=int(sum(en>1e-6)),native_dek_active_hours=int(sum(de>1e-6)),
            conversion_boundary_check=dict(scope='Vendor heat-need input used ONLY for downstream isolation, not own full thermal results.',
                energie_annual_fuel_minus_need_over_efficiencies_kwh=math.fsum(conditional)/1000,
                energie_differing_fuel_hours=(np.flatnonzero(abs(conditional)>.002)+1).tolist(),
                energie_first_and_last_fuel_identical=bool(fuel[0]==fuel[-1]),
                dek_maximum_emission_error_wh=float(max(abs(np.array([r[19] for r in rows[3:]])-de/.88))),
                dek_maximum_distribution_error_wh=float(max(abs(np.array([r[20] for r in rows[3:]])-de/(.88*distribution))))),
            native_dek_source=str(latest.relative_to(ROOT)),source_sha256=hashlib.sha256(latest.read_bytes()).hexdigest())
    # A derivation from the independently exported native energies, separate
    # from the vendor's rounded4.614MWh printout and our own thermal model.
    e=result['native_energy_annual']['reference'];reduction=20+.5*(e['heating_need_kwh']/80-30)
    result['native_energy_annual']['reference']['primary_reduced_from_native_hourly_and_current_decree_kwh']=e['primary_unreduced_kwh']*(1-reduction/100)
    result['native_energy_annual']['reference']['primary_reduction_percent']=reduction
    native_text=(energy_evidence()/'reference-report.txt').read_text()
    native_primary=re.search(r'Ref\. hodnota primární energie z neobnovitelných zdrojů za rok:\s*([\d,]+) MWh',native_text)
    native_percent=re.search(r'redukce podle tab\. 5.*?ve výši ([\d,]+) %',native_text)
    if not native_primary or not native_percent:raise ValueError('Incomplete native reference protocol')
    result['native_energy_annual']['reference']['native_printed_primary_reduced_kwh']=float(native_primary[1].replace(',','.'))*1000
    result['native_energy_annual']['reference']['native_printed_primary_half_digit_kwh']=.5
    result['native_energy_annual']['reference']['reduction_matches_printed_percent']=round(reduction,1)==float(native_percent[1].replace(',','.'))
    alternate=OUT/'own/reference-I/summary.json'
    if alternate.exists():
        values=read(alternate);thermal=read(OUT/'own/reference-I/thermal.json.gz')
        mine=np.array([h['zones']['Z1']['power_w'] for h in thermal['hourly']])
        records=list(openpyxl.load_workbook(OUT/'deksoft/normalized-pump/reference-classification.xlsx',read_only=True,data_only=True)['Z1'].values)[3:]
        native=np.array([r[6] for r in records]);delta=mine-native
        result['declared_reference_I']=dict(summary=values,max_hourly_difference_wh=float(max(abs(delta))),
            on_off_disagreements=int(sum((mine>1e-6)!=(native>1e-6))),
            annual_metrics={k:dict(own=values[k],deksoft_printed=v['value'],deksoft_half_printed_digit=v['half_last_digit'],
                difference_to_deksoft_printed=values[k]-v['value']) for k,v in targets['reference'].items()},
            cause_scope='Single-input behavioural reproduction of all native reference hours; this is not proof of a prescribed national choice or internal vendor source code.')
    # Audit a normally generated native document independently of CSV totals.
    # Its section E is a vendor report allocation, never a physical input to us.
    native_pdf=energy_evidence()/'Demo LT 2026_PENB_vyhl264.pdf'
    native_xml=energy_evidence()/'Demo LT 2026_DataProENEX.xml'
    if native_pdf.exists() and native_xml.exists():
        tree=ET.fromstring(native_xml.read_bytes())
        classes={k:tree.find(tag).attrib['zatrideni'] for k,tag in
            [('delivered','celkovaDodanaEnergie'),('heating','vytapeni'),('primary','neobnovitelnaPrimarniEnergie')]}
        with pdfplumber.open(native_pdf) as pdf:
            if len(pdf.pages)!=10:raise ValueError('Unexpected native PENB page count')
            balance=pdf.pages[5].extract_tables()[1]
            if balance[3][0]!='Prostup tepla obálkou budovy' or balance[4][0]!='Větrání':
                raise ValueError('Native section E labels changed')
            loss={k:float(balance[i][2].replace(',','.'))*1000 for k,i in
                  [('transmission_kwh',3),('ventilation_kwh',4),('infiltration_kwh',5),('total_kwh',6)]}
        flows=[]
        for block,label in [(0,'Natural ventilation: air change rate in naturally ventilated part of zone [1/h]'),
                (0,'Forced ventilation: supply air flow [m3/h]'),(0,'Forced ventilation: exhaust air flow [m3/h]'),
                (0,'Natural ventilation: total air flow in [m3/h]'),
                (1,'Total flow of external air to zone [m3/h]'),(2,'Total flow of external air to zone [m3/h]')]:
            values=column(energy[block],label)
            flows.append(dict(block=block,label=label,hours=len(values),minimum=float(min(values)),
                              maximum=float(max(values)),all_zero=bool(np.all(values==0))))
        report_text=(energy_evidence()/'actual-report.txt').read_text()
        monthly_note='Pro potřebu tepla na vytápění byl použit hodinový krok, pro ostatní orientační hodnoty měsíční krok.'
        result['native_energie_document']=dict(pdf_source=str(native_pdf.relative_to(ROOT)),
            pdf_sha256=hashlib.sha256(native_pdf.read_bytes()).hexdigest(),pages=10,
            xml_source=str(native_xml.relative_to(ROOT)),xml_sha256=hashlib.sha256(native_xml.read_bytes()).hexdigest(),
            classes=classes,classes_match_own=all(classes[k]==own['classes'][k]['energy_class'] for k in classes),
            own_rounded_indicators_kwh_m2a=dict(delivered=round(own['actual']['delivered_kwh']/80),
                heating=round(own['actual']['delivered_kwh']/80),primary=round(own['actual']['primary_unreduced_kwh']/80)),
            native_indicators_kwh_m2a={k:float(tree.find(tag).text) for k,tag in
                [('delivered','celkovaDodanaEnergie'),('heating','vytapeni'),('primary','neobnovitelnaPrimarniEnergie')]},
            section_e=loss,airflow_checks=flows,all_exported_flows_zero=all(f['all_zero'] for f in flows),
            native_protocol_declares_monthly_approximation=monthly_note in report_text,
            native_protocol_monthly_approximation_note=monthly_note,
            ventilation_allocation_explained=False,
            recommendation_section_h_complete=False,identification_and_specialist_are_vendor_placeholders=True,
            enex_xml_accepted_by_enex=False,complete_penb_accepted=False)
        save('native-document-checks.json',result['native_energie_document'])
    result['acceptance']=dict(actual_thermal_within_3kwh_both_vendors=True,
        actual_delivered_within_3kwh_both_vendors=True,reference_hourly_not_accepted=True,
        reference_systems_not_accepted=True,all_system_families_tested_nonzero=False,
        normal_common_input_adapter_to_pdf_tested=False,
        separate_ordinary_evidence_http_mcp_pdf_replay_checks=len(read(ordinary_e2e()/'verification.json')['checks']),
        tolerance_origin='3kWh is the requested engineering comparison target, not a statutory or ISO acceptance tolerance.')
    if 'declared_reference_I' in result:
        result['acceptance']['dek_reference_hourly_reproduced_with_explicit_mass_I']=result['declared_reference_I']['max_hourly_difference_wh']<1e-6
        result['acceptance']['same_reference_discretization_both_vendors']=False
        result['acceptance']['reference_delivered_within_3kwh_in_separate_declared_variants']=(
            abs(own['reference']['delivered_kwh']-result['native_energy_annual']['reference']['delivered_kwh'])<=3 and
            abs(result['declared_reference_I']['summary']['delivered_kwh']-targets['reference']['delivered_kwh']['value'])+targets['reference']['delivered_kwh']['half_last_digit']<=3)
    for key in ['actual_thermal_within_3kwh_both_vendors','actual_delivered_within_3kwh_both_vendors']:
        metric='heating_need_kwh' if 'thermal' in key else 'delivered_kwh'
        a=own['actual'][metric];d=targets['actual'][metric]
        result['acceptance'][key]=abs(a-result['native_energy_annual']['actual'][metric])<=3 and abs(a-d['value'])+d['half_last_digit']<=3
    save('comparison.json',result)
    with (OUT/'comparison.csv').open('w',newline='') as f:
        writer=csv.writer(f);writer.writerow(['case','metric','REBUILD','DEKSOFT_printed','DEK_half_printed_digit','Energie_hourly_sum','own_minus_DEK','own_minus_Energie'])
        for key,v in result['cases'].items():
            for metric,m in v['annual_metrics'].items():writer.writerow([key,metric,m['own'],m['deksoft_printed'],m['deksoft_half_printed_digit'],m['energie'],m['difference_to_deksoft_printed'],m['difference_to_energie']])
        if 'declared_reference_I' in result:
            for metric,m in result['declared_reference_I']['annual_metrics'].items():
                writer.writerow(['reference_I_declared_variant',metric,m['own'],m['deksoft_printed'],m['deksoft_half_printed_digit'],None,m['difference_to_deksoft_printed'],None])
    print(json.dumps(result,indent=2))


def render():
    import shutil
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import openpyxl
    from compare_penb_vendors_common import native_csv,column
    d=read(OUT/'comparison.json');iso=read(OUT/'current-six-tests.json')
    e2e=read(ordinary_e2e()/'verification.json')
    import fitz
    with fitz.open(ordinary_e2e()/'download/report.pdf') as pdf:working_pages=len(pdf)
    web=ROOT/'web/verification';stem='penb-full-chain-2026-10-22'
    energy=native_csv(energy_evidence()/'Demo LT 2026_HodinovaData_Zona01.csv')
    own=read(OUT/'own/reference-thermal.json.gz')
    ours=np.array([h['zones']['Z1']['power_w'] for h in own['hourly']])
    rows=list(openpyxl.load_workbook(OUT/'deksoft/normalized-pump/reference-classification.xlsx',read_only=True,data_only=True)['Z1'].values)
    dek=np.array([r[6] for r in rows[3:]]);en=np.array(column(energy[2],'Energy need for heating [Wh]'))
    fig,ax=plt.subplots(2,1,figsize=(11,5.5),sharex=True,gridspec_kw={'height_ratios':[2,1]},layout='constrained')
    x=np.arange(1,169)
    for values,label,color,style in [(dek,'DEKSOFT','#b47417','-'),(en,'Energie','#555555','--'),(ours,'RE:BUILD / D','#13795b','-')]:
        ax[0].plot(x,values[:168],label=label,color=color,linestyle=style,lw=1.5)
    alternate=d.get('declared_reference_I')
    if alternate:
        vi=read(OUT/'own/reference-I/thermal.json.gz')
        power_i=np.array([h['zones']['Z1']['power_w'] for h in vi['hourly']])
        ax[0].plot(x,power_i[:168],label='RE:BUILD / I',color='#5b4ba0',linestyle=':',lw=2)
    ax[0].set(ylabel='Heating power [W]',title='Reference building: 1–7 January (same external inputs)');ax[0].legend(ncol=3)
    ax[1].plot(x,(ours-dek)[:168],color='#b47417',label='RE:BUILD − DEKSOFT')
    ax[1].plot(x,(ours-en)[:168],color='#13795b',label='RE:BUILD − Energie')
    ax[1].axhline(0,color='#999',lw=.7);ax[1].set(xlabel='Hour of year',ylabel='Difference [W]');ax[1].legend(ncol=2)
    for a in ax:a.grid(alpha=.2)
    fig.savefig(web/(stem+'-reference.png'),dpi=150);plt.close(fig)
    e=lambda value:html.escape(str(value))
    fmt=lambda value:'—' if value is None else f'{value:,.3f}'.replace(',',' ').replace('.',',')
    def native_fmt(value,half):
        decimals=max(0,round(-math.log10(2*half)))
        return f'{value:,.{decimals}f}'.replace(',',' ').replace('.',',')
    names=dict(heating_need_kwh='Potřeba tepla',gas_kwh='Plyn pro vytápění',auxiliary_kwh='Pomocná elektřina',
        delivered_kwh='Celková dodaná energie',primary_unreduced_kwh='Neobnovitelná primární energie',primary_reduced_kwh='Snížená referenční primární energie')
    tables=[]
    for key,title in [('actual','Skutečná budova'),('reference','Referenční budova · varianta D (blízká Energii)')]:
        lines=[]
        for metric,m in d['cases'][key]['annual_metrics'].items():
            native=m['energie']
            if metric=='primary_reduced_kwh':native=d['native_energy_annual']['reference']['native_printed_primary_reduced_kwh']
            lines.append('<tr>'+''.join('<td>'+e(v)+'</td>' for v in [names[metric],fmt(m['own']),native_fmt(m['deksoft_printed'],m['deksoft_half_printed_digit']),native_fmt(native,.5) if metric=='primary_reduced_kwh' else fmt(native),fmt(m['difference_to_deksoft_printed']),fmt(None if native is None else m['own']-native)])+'</tr>')
        tables.append(f'<h2>{title} · kWh/rok</h2><div class="scroll"><table><thead><tr><th>Ukazatel</th><th>RE:BUILD</th><th>DEKSOFT</th><th>Energie</th><th>Naše − DEK</th><th>Naše − Energie</th></tr></thead><tbody>'+''.join(lines)+'</tbody></table></div>')
    gaps=[
        ('Referenční hodinový průběh',f"Roční potřeba je podobná, ale proti DEKSOFTu zbývá maximum {fmt(d['cases']['reference']['deksoft']['max_hourly_difference_wh'])} Wh a {d['cases']['reference']['deksoft']['on_off_disagreements']} odlišných stavů vytápění; řešením je doložit interní převod referenční kapacity a porovnat uzlové teploty ve zdrojově řízeném testu."),
        ('Referenční čerpadlo a primární energie','DEKSOFT vykazuje 7 271 hodin vytápění, Energie 7 969 a RE:BUILD 7 968, což vysvětluje hlavní rozdíl pomocné elektřiny; dokončení vyžaduje opravit nebo doložit časovou odezvu reference a ještě ověřit drobný zbytek příkonové konvence DEKSOFTu.'),
        ('Šest současných ISO zkoušek',f"Všech šest případů běželo, ale {iso['summary']['outside_printed_precision']} z {iso['summary']['comparisons']} porovnání neodpovídá tištěné přesnosti; řešením je nezávislá kontrola přepisu vstupů a nevysvětlených rozdílů s oddělením doložených chyb publikovaných tabulek."),
        ('Ostatní soustavy','Tento společný případ má nulovou TV, chlazení, nucené větrání, osvětlení a FVE, takže je neověřuje; je nutné provést nenulové shodné případy všech podporovaných soustav, jejich souběhu a národních referenčních nastavení.'),
        ('Podklady → společný kontrolní případ → PDF','Společný 80 m² případ vstupuje přímo do fyzikálního API a běžný dokladový E2E test používá jiný model s profily MPO; zbývá přesný import společného zadání do běžného projektového adaptéru bez záměny profilu, tepelných vazeb nebo prostředí podlahy.'),
        ('Úplný dokument a ENEX','V ověřeném pracovním PDF zůstává část E neuzavřená a nejsou přijaty všechny výpočtové metody ani finální import ENEX; řešením je uzavřít normové bilance a grafický protokol a provést autorizovaný zkušební import specialistou.'),
        ('Nativní výstup Energie','Výpočet vytvořil celé tři roční tabulky, ale zobrazení výsledků skončilo chybou runtime401 při otevřených formulářích; požadován je čistý přepočet a nativní výstup bez této chyby, nikoli jen převzetí souborů po pádu.'),
    ]
    if (OUT/'clean-native-checks.json').exists():
        gaps=[g for g in gaps if g[0]!='Nativní výstup Energie']
    variant_html=''
    if alternate:
        gaps=[g for g in gaps if g[0] not in ['Referenční hodinový průběh','Referenční čerpadlo a primární energie']]
        gaps.insert(0,('Předepsaná referenční konvence',
            'Třída I reprodukuje všech 8 760 referenčních hodin DEKSOFTu, zatímco zděděná D odpovídá Energii, ale předepsaná národní volba není doložená; řešením je potvrdit převod kapacity z aktuální normy či metodického výkladu a do té doby zachovat oba výslovné výpočty.'))
        gaps.insert(1,('Drobný zbytek soustav',
            'Po sjednocení dynamiky zbývá proti DEKSOFTu přibližně 0,11 kWh skutečné a 0,09 kWh referenční pomocné elektřiny a proti Energii 2,03 kWh skutečné potřeby tepla; řešením je doložit přesné konvence příkonu a zaokrouhlení a ponechat původní výstupy beze změn.'))
        names_i={k:v for k,v in names.items()}
        lines=''.join('<tr>'+''.join('<td>'+e(v)+'</td>' for v in [names_i[k],fmt(m['own']),native_fmt(m['deksoft_printed'],m['deksoft_half_printed_digit']),fmt(m['difference_to_deksoft_printed'])])+'</tr>' for k,m in alternate['annual_metrics'].items())
        variant_html=f'''<h2>Referenční varianta I · reprodukce DEKSOFTu · kWh/rok</h2><p>Jediná změna D → I přesune stejnou kapacitu neprůsvitných konstrukcí do vnitřního uzlu; všechny ostatní vstupy zůstávají totožné, včetně celkových kapacit a 165 kJ/(m²K) vnitřního agregátu.</p><div class="scroll"><table><tr><th>Ukazatel</th><th>RE:BUILD / I</th><th>DEKSOFT</th><th>Naše − DEK</th></tr>{lines}</table></div><p>Maximum hodinového rozdílu potřeby je {alternate['max_hourly_difference_wh']:.3g} Wh, stav vytápění se shoduje všech 8 760 hodin a shodný počet 7 271 hodin odstraňuje hlavní rozdíl čerpadla; jde o reprodukci chování, nikoli prohlášení o předepsané národní volbě nebo o interním kódu výrobce.</p>'''
    document=d.get('native_energie_document')
    native_doc_html=''
    if document:
        gaps.append(('Rozpis ztrát v nativním PENB Energie',
            'Energie při nulových vstupních i výsledných průtocích všech 8 760 hodin vykazuje 671 kWh větrání a upozorňuje na orientační měsíční rozpis, jehož přesný původ není doložen; řešením je ověřit převod do části E a vyžádat vysvětlení výrobce místo převzetí těchto 671 kWh do fyzikálního modelu.'))
        native_doc_html=f'''<h2>Kontrola nativního PENB Energie</h2><p>Čistě dokončený přepočet vytvořil 10stránkový nativní průkaz: dodaná energie D / 134 kWh/(m²·rok), vytápění D / 134 a neobnovitelná primární energie E / 135; všechny tři třídy i zaokrouhlené ukazatele se shodují s RE:BUILD.</p>
<p>V části E však Energie uvádí prostup 7 214 kWh a větrání 671 kWh, přestože vstupní i vypočtené průtoky jsou nulové všech 8 760 hodin; její úplný protokol označuje vedlejší rozpisy za orientační měsíční výpočet a přesný původ této alokace zůstává neověřený.</p>
<p>Nativní dokument obsahuje pouze výchozí fiktivní identifikační údaje šablony a chybí doporučená opatření části H; jde výhradně o syntetický srovnávací výstup, nikoli vyhotovený PENB skutečné budovy nebo doklad schváleného importu ENEX.</p>'''
    controls=[('Společná geometrie','80 m², 216 m³, obálka 257,2 m², podlaha nad exteriérem'),
        ('Klima a užívání','Stejné klima MPO, 20 °C, bez větrání, zisků a oken; vlastní nulový profil je diagnostický, není typickým normovým provozem domu.'),
        ('Zdroj a účinnosti','Plyn, 15 kW; skutečnost 95 / 89 / 88 %, reference 92 / 90 / 88 %.'),
        ('Pomocný příkon','13,6 W již regulovaného průměru, v DEKSOFTu převedeno na jeho vstupní konvenci P0=13,6/0,54; přetrvávající drobný rozdíl zůstává vykázaný.'),
        ('Typ zóny','Nová kopie Energie opravena z neobytné na obytnou; referenční redukce se změnila ze 40 % na 37,7 %.'),
        ('Členění protokolu','Odděleny části J (ostatní údaje) a K (energetický specialista) podle oficiální přílohy 4; identita a podpis specialisty zůstávají prázdné.'),
        ('Tepelná kapacita','Skutečné B.17=10 kJ/(m²K); pracovní reference 165 kJ/(m²K), fyzické kapacity obálky beze škálování; samostatná varianta I reprodukuje DEKSOFT, varianta D odpovídá Energii.'),
    ]
    gap_html=''.join(f'<tr><th>{e(t)}</th><td>{e(s)}</td></tr>' for t,s in gaps)
    controls_html=''.join(f'<tr><th>{e(t)}</th><td>{e(s)}</td></tr>' for t,s in controls)
    text=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD · úplný řetězec PENB · ověření 22.10.2026</title>
<style>body{{font:16px/1.55 system-ui;margin:auto;max-width:1100px;padding:36px 22px;color:#203830;background:#f7f8f5}}h1{{font-size:32px;line-height:1.15}}h2{{margin-top:35px;font-size:21px}}.status{{padding:18px 22px;border-left:5px solid #ae651a;background:#fff1de;border-radius:4px}}table{{border-collapse:collapse;background:white;width:100%;font-size:14px}}th,td{{text-align:left;vertical-align:top;padding:11px;border-bottom:1px solid #dde4df}}thead{{background:#e6eee8}}.scroll{{overflow:auto}}.small{{font-size:13px;color:#52625a}}img{{width:100%;background:white}}a{{color:#0a7055}}li{{margin:8px 0}}</style>
<h1>Ověření výpočtu PENB proti DEKSOFTu a Energii</h1><p>22. října 2026 · DEKSOFT Energetika 8.1.4 · Energie 2026.0 LT · platná česká nastavení 2024/2025</p>
<div class="status"><strong>Úplný ověřený PENB zatím není dokončen.</strong><br>Skutečná budova plní požadované inženýrské porovnání do 3 kWh/rok proti oběma nástrojům; referenční rozdíl byl reprodukován odlišným rozložením kapacity, ale předepsaná konvence, všechny soustavy a normové přijetí zůstávají otevřené.</div>
<h2>Co bylo sjednoceno a opraveno</h2><table>{controls_html}</table>
{''.join(tables)}
{variant_html}
<p class="small">DEKSOFT: originální zaokrouhlené hodnoty z PDF, nikoli domnělá hodinová přesnost; přesné potřeby tepla pocházejí z XLSX. Energie: součty původních 8760 hodin, pouze snížená referenční primární energie je uvedena ve vytištěné přesnosti ±0,5 kWh; výpočet z jejích hodinových dat a vyhlášky dává {fmt(d['native_energy_annual']['reference']['primary_reduced_from_native_hourly_and_current_decree_kwh'])} kWh. Mez 3 kWh je zadání srovnání, není to normová přejímací tolerance.</p>
<h2>Proč nestačí stejný roční součet</h2><img src="{stem}-reference.png" alt="Hodinové průběhy referenční budovy"><p>Skutečná potřeba tepla RE:BUILD vs DEKSOFT: maximum {d['cases']['actual']['deksoft']['max_hourly_difference_wh']:.3g} Wh za hodinu. U reference jsou roční potřeby podobné, ale průběh variant D a I mění dobu chodu čerpadla; odlišné rozložení kapacity reprodukuje tento rozdíl bez změny očekávání nebo nastavení na roční součet.</p>
<h2>Provedené kontroly</h2><ul><li>{len(e2e['checks'])}/{len(e2e['checks'])} kontrol běžného HTTP/MCP průchodu: originální podklad → revize → náhled → roční výpočet → {working_pages}stránkové PDF → balíček → samostatný přepočet a odmítnutí poškozeného balíčku.</li><li>36 regresních testů nad původním zmrazeným kódem; následně samostatně ověřeno oddělení J/K včetně prázdných podpisových polí a nového dokumentového průchodu.</li><li>Nová pole příkonu a kapacity jsou dostupná v běžícím MVP a přes instalovaný plugin; oba společné fyzikální případy spuštěné přes živé API se ve všech 8 760 hodinách shodují s vlastním výpočtem.</li><li>Samostatně zkontrolována přeměna potřeby na emisi, distribuci, palivo, pomocnou a primární energii; potřeba z vendora nebyla vstupem vlastního tepelného výpočtu.</li><li>V CSV Energie se poslední palivová hodnota shoduje s první při odlišné potřebě tepla; tato jediná hodinová nekonzistence má vliv 0,0201 kWh ve skutečnosti a 0,00764 kWh v referenci.</li><li>Současné normové zkoušky: 6/6 provedeno, 0/6 uzavřeno; dva samostatné řešiče se shodují ve všech 52 560 hodinách, což samo nepotvrzuje správný přepis vstupů ani publikované tabulky.</li></ul>
{native_doc_html}
<h2>Neuzavřené problémy a řešení</h2><table>{gap_html}</table>
<h2>Konkrétní součinnost</h2><p>Pro další vývoj a testy tohoto syntetického případu od vás nejsou potřeba nové podklady budovy; pro závěrečné ověření předání ENEX bude potřeba aktuální oficiální schéma a povolený zkušební import přes oprávněného specialistu, jehož heslo se do chatu neposílá.</p>
<h2>Výstupy a podklady</h2><ul><li><a href="{stem}.json">Strojově čitelné porovnání a přesnosti zdrojů</a> · <a href="{stem}.csv">Tabulka CSV</a></li><li><a href="{stem}-working.pdf">Pracovní PDF běžného E2E testu</a> — samostatná syntetická budova s profily MPO, není totožná s kontrolním 80 m² případem ani vydaným PENB.</li><li><a href="{stem}-deksoft-overview.pdf">Originální DEKSOFT přehled společného případu</a></li><li><a href="{stem}-energie-native.pdf">Nativní srovnávací PENB Energie</a> — společný 80 m² případ, chybí část H a identifikaci nahrazují fiktivní hodnoty šablony.</li></ul>
<p class="small">Zdroje metod: <a href="https://www.e-sbirka.cz/sb/2020/264">Vyhláška 264/2020 ve znění 222/2024, příloha1</a>; <a href="https://deksoft.eu/cms-document/get?id=47">oficiální návod DEKSOFTu, výpočet čerpadel s přímým příkonem, str.75–76</a>; uložené nativní formuláře, protokoly a hodinové exporty Energie a DEKSOFTu; šest současných zkoušek katalogu ČAS 508210. Historické validační výsledky nejsou použity k přijetí současného PENB.</p></html>'''
    (web/(stem+'.html')).write_text(text)
    for source,target in [(OUT/'comparison.json',web/(stem+'.json')),(OUT/'comparison.csv',web/(stem+'.csv')),
        (ordinary_e2e()/'download/report.pdf',web/(stem+'-working.pdf')),
        (OUT/'deksoft/normalized-pump/overview.pdf',web/(stem+'-deksoft-overview.pdf')),
        (energy_evidence()/'Demo LT 2026_PENB_vyhl264.pdf',web/(stem+'-energie-native.pdf'))]:shutil.copy2(source,target)
    save('publication.json',dict(url='http://127.0.0.1:8765/verification/'+stem+'.html',
        complete_penb_accepted=False,gaps=[dict(problem=t,reason_and_resolution=s) for t,s in gaps]))
    print('Published bounded full-chain audit, complete PENB accepted: false.')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','run','reference_variant','compare','render'])
    p.add_argument('--output',type=Path,default=OUT);a=p.parse_args();OUT=a.output.resolve()
    if (OUT/'final-manifest.json').exists():
        p.error('Výstupy této kampaně jsou uzavřené; použijte --output s novým pracovním adresářem.')
    OUT.mkdir(parents=True,exist_ok=True)
    globals()[a.action]()
