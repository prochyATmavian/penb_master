"""Local ENEX draft in the structure observed in Energie 2026 LT.

This is deliberately not an XSD implementation or a submission client. Values
come from our assessment, never from the vendor sample. Unknown codebook and
nameplate fields are omitted and listed in a separate, reproducible audit.
"""
import base64
import hashlib
import json
import math
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from numbers import Real
from typing import Annotated, Literal
from xml.etree import ElementTree as ET
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_enex_metadata import SeasonalHeatPumpGenerator, Zone as ZoneReporting

VERSION = 'enex-observed-current-reporting-9'
PREVIOUS_CONSTRUCTION_VERSION = 'enex-observed-current-reporting-8'
PREVIOUS_PRESSURE_VERSION = 'enex-observed-current-reporting-7'
PREVIOUS_EQUIPMENT_VERSION = 'enex-observed-current-reporting-6'
PREVIOUS_PRODUCTION_VERSION = 'enex-observed-current-reporting-5'
PREVIOUS_HOURLY_VERSION = 'enex-observed-current-reporting-4'
PREVIOUS_SOLAR_VERSION = 'enex-observed-current-reporting-3'
PREVIOUS_VERSION = 'enex-observed-current-reporting-2'
REPORTING_VERSIONS = (VERSION, PREVIOUS_CONSTRUCTION_VERSION, PREVIOUS_PRESSURE_VERSION, PREVIOUS_EQUIPMENT_VERSION, PREVIOUS_PRODUCTION_VERSION, PREVIOUS_HOURLY_VERSION,
                      PREVIOUS_SOLAR_VERSION, PREVIOUS_VERSION)
SOURCE_SHA256 = 'c788194d56db993b9fb21b622b9186fb00d093b0b0436a7e40a39a8f1b28ffb0'
SOURCE_LOCATOR = 'Energie 2026.0 LT / BG27_DataProENEX.xml / 2026-10-25'

CODEBOOK_FIELDS = {
    'purpose': ('ucelZprac', 'ucel'),
    'building_type': ('typBudovy', 'typ'),
    'construction_type': ('zona/konstrukceObalky/typKonstrukce', None),
    'ventilation_type': ('zona/typVetracihoSystemu', 'typSystemu'),
    'heating_source_type': ('zona/typZdrojeTepla', 'typZdroje'),
    'dhw_source_type': ('zona/typZdrojeTeplaTepleVody', 'typZdroje'),
    'production_type': ('vyrobnaEnergie/vyrobnaEnergieTyp', 'typ'),
    'source_carrier': ('zona/*/energonositelZdroje', 'energonositel'),
    'delivered_carrier': ('podilEnergonositeluDodaneEnergii/energonositelPodil', 'energonositel'),
}


class LocalCodebook(Model):
    source_basis: Basis
    values: dict[str, Annotated[set[Annotated[str, Field(min_length=1, max_length=300)]],
                                Field(min_length=1, max_length=2000)]] = Field(min_length=1, max_length=9)

    @model_validator(mode='after')
    def known_categories(self):
        if self.values.keys() - CODEBOOK_FIELDS.keys():
            raise ValueError('Místní číselník obsahuje neznámou kategorii ENEX.')
        return self


class LocalSchemaBundle(Model):
    xsd_base64: str = Field(min_length=1, max_length=350_000)
    entry_name: str = Field(default='__entry__.xsd', min_length=1, max_length=255,
        description='Původní název vstupního XSD, pokud na něj odkazují závislosti.')
    dependencies_base64: dict[str, Annotated[str, Field(min_length=1, max_length=350_000)]] = Field(
        default_factory=dict, max_length=32)
    codebook: LocalCodebook | None = None

    def validate_xml(self, xml):
        return validate_local_xsd(xml,
            base64.b64decode(self.xsd_base64, validate=True),
            dependencies={path: base64.b64decode(content, validate=True)
                          for path, content in self.dependencies_base64.items()},
            entry_name=self.entry_name, codebook=self.codebook)


class LocalValidationRequest(LocalSchemaBundle):
    xml_base64: str = Field(min_length=1, max_length=2_800_000)

    def validate_bundle(self):
        return self.validate_xml(base64.b64decode(self.xml_base64, validate=True))


class SolarThermalProductionMapping(Model):
    type_code: str = Field(min_length=1, max_length=300)
    source_basis: Basis
    reporting_boundary: Literal['dedicated_solar_store_useful_output_to_building_services']


class Metadata(Model):
    source_basis: Basis
    purpose_code: str | None = Field(default=None, min_length=1, max_length=200)
    building_type_code: str | None = Field(default=None, min_length=1, max_length=200)
    commissioning_year: int | None = Field(default=None, ge=1, le=9999)
    # Explicit code mappings are hypotheses until the official codebook is read.
    construction_type_codes: dict[str, str] = Field(default_factory=dict, max_length=10000)
    construction_in_calculation: dict[str, bool] = Field(default_factory=dict,max_length=10000,exclude_if=lambda v:not v,
        description='Výslovný vykazovací atribut pozorovaného ENEX XML; neurčuje zahrnutí prvku do našeho tepelného výpočtu.')
    zones: dict[str,ZoneReporting] = Field(default_factory=dict,max_length=20,exclude_if=lambda v:not v)
    carrier_codes: dict[str,str] = Field(default_factory=dict,max_length=50,exclude_if=lambda v:not v)
    solar_thermal_production: SolarThermalProductionMapping | None = Field(
        default=None, exclude_if=lambda value: value is None)


def contract():
    return dict(version=VERSION, xml_adapter_implemented=True,
        export_file='enex-draft.xml', audit_file='enex-export-audit.json',
        local_package_file='enex-local-package.zip',
        local_package_path='/api/projects/{project_id}/penb/pipeline/{job_id}/enex-package',
        pipeline_local_validation_path='/api/projects/{project_id}/penb/pipeline/{job_id}/validate-enex-xsd',
        format='observed_energie2026_xml_draft', metadata_schema=Metadata.model_json_schema(),
        source=dict(locator=SOURCE_LOCATOR, sha256=SOURCE_SHA256),
        xsd_validation_performed=False, official_import_test_performed=False,
        official_codebook_verified=False, can_submit=False, can_issue=False,
        development_blocking=False, verification_status='active_export_implementation',
        deferred_scope='authenticated_portal_submission_only',
        todo=['Actual authenticated submission/upload to ENEX portal.'],
        required_work=['Obtain current official XSD/codebooks and verify this observed-format adapter against them.'],
        local_codebook_categories=sorted(CODEBOOK_FIELDS),
        reporting_sources='native Energie2026 and retained DEKSOFT8.1.4 XML; not an official schema',
        explicit_reporting_mappings_implemented=True)


def validate_local_xsd(xml: bytes, xsd: bytes, *, dependencies: dict[str, bytes] | None = None,
                       entry_name: str = '__entry__.xsd', codebook: LocalCodebook | None = None) -> dict:
    """Check a local draft against an explicitly supplied XSD bundle."""
    from pathlib import PurePosixPath
    from urllib.parse import urljoin
    from lxml import etree
    import re

    origin = 'https://enex-schema.invalid/'
    path_pattern = re.compile(r'(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.xsd')
    if '/' in entry_name or not path_pattern.fullmatch(entry_name):
        raise ValueError('Vstupní XSD musí mít název souboru bez adresáře.')
    files = {entry_name: xsd}
    for path, data in (dependencies or {}).items():
        if path == entry_name or not path_pattern.fullmatch(path) or set(path.split('/')) & {'.', '..'}:
            raise ValueError('Neplatná relativní cesta XSD v místním balíčku.')
        files[path] = data

    class BundleResolver(etree.Resolver):
        def resolve(self, url, public_id, context):
            path = url.removeprefix(origin)
            if not url.startswith(origin) or path not in files:
                raise OSError('XSD závislost není v dodaném místním balíčku.')
            return self.resolve_string(files[path], context, base_url=url)

    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    parser.resolvers.add(BundleResolver())
    namespace = '{http://www.w3.org/2001/XMLSchema}'
    reference_tags = {namespace+name for name in ('include','import','redefine','override')}
    roots = {}
    try:
        document = etree.fromstring(xml, parser)
        for path, data in files.items():
            roots[path] = etree.fromstring(data, parser, base_url=origin+path)
    except etree.XMLSyntaxError as error:
        raise ValueError(f'XML nebo XSD nelze načíst: {error}') from error
    for node in [document,*roots.values()]:
        if node.getroottree().docinfo.doctype:
            raise ValueError('Místní kontrola ENEX nepřijímá XML ani XSD s deklarací DTD.')
    for path, schema_root in roots.items():
        if schema_root.tag != namespace+'schema':
            raise ValueError(f'Soubor {path} v balíčku nemá kořen XSD schématu.')
        for node in schema_root:
            if node.tag not in reference_tags:
                continue
            location = node.get('schemaLocation','')
            # A nested schema may refer to a sibling directory, but never
            # above the bundle root or outside the supplied dependency list.
            depth = len(PurePosixPath(path).parent.parts)
            stays_in_bundle = True
            for segment in location.split('/')[:-1]:
                depth += 0 if segment == '.' else -1 if segment == '..' else 1
                if depth < 0:
                    stays_in_bundle = False
                    break
            target_path = urljoin(origin+path,location).removeprefix(origin)
            if (not path_pattern.fullmatch(location) or not stays_in_bundle
                    or node.base != origin+path or target_path not in roots):
                raise ValueError('Místní kontrola ENEX vyžaduje XSD bez nedodaných externích závislostí.')
            # libxml can ignore a wrong import namespace when the entry
            # never references that import, yet report a valid document.
            if node.tag == namespace+'import' and node.get('namespace') != roots[target_path].get('targetNamespace'):
                raise ValueError(f'Import {location} v {path} neodpovídá jmennému prostoru dodaného XSD.')
    try:
        schema = etree.XMLSchema(roots[entry_name])
    except (etree.XMLSchemaParseError, OSError) as error:
        raise ValueError(f'Neplatné místní XSD: {error}') from error
    valid = schema.validate(document)
    file_hashes = {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}
    bundle = json.dumps(dict(entry_name=entry_name, files=file_hashes),
        sort_keys=True, separators=(',', ':')).encode('utf-8')
    receipt = dict(valid=valid, entry_name=entry_name, xsd_sha256=file_hashes.pop(entry_name),
        dependency_sha256=dict(sorted(file_hashes.items())),
        schema_bundle_sha256=hashlib.sha256(bundle).hexdigest(),
        xml_sha256=hashlib.sha256(xml).hexdigest(), official_schema_verified=False,
        errors=[dict(line=e.line, path=e.path, type=e.type_name, message=e.message) for e in schema.error_log])
    if codebook is not None:
        codes = _check_local_codebook(document, codebook)
        receipt.update(xsd_valid=valid, valid=valid and codes['valid'], local_codebook_check=codes)
    return receipt


def _check_local_codebook(document, codebook):
    if document.tag != 'penb':
        raise ValueError('Místní číselník vyžaduje pozorovanou strukturu ENEX s kořenem penb bez namespace.')
    tree = document.getroottree()
    checked, uncovered, invalid = {}, [], []
    present = {}
    for category, (path, attribute) in CODEBOOK_FIELDS.items():
        entries = document.findall(path)
        if not entries:
            continue
        present[category] = len(entries)
        if category not in codebook.values:
            uncovered.append(category)
        else:
            checked[category] = len(entries)
        for entry in entries:
            value = entry.get(attribute) if attribute else entry.text
            allowed = codebook.values.get(category)
            if value is None or not value.strip() or (allowed is not None and value not in allowed):
                invalid.append(dict(category=category, value=value,
                    path=tree.getpath(entry) + ('/@' + attribute if attribute else '')))
    operands = dict(source_basis=codebook.source_basis.model_dump(mode='json'),
                    values={key: sorted(values) for key, values in codebook.values.items()})
    serialized = json.dumps(operands, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return dict(valid=not invalid and not uncovered, checked_entries_by_category=checked,
                uncovered_categories=uncovered, invalid_entries=invalid,
                present_entries_by_category=present,
                unused_supplied_categories=sorted(codebook.values.keys()-present.keys()),
                coverage_status=('no_code_entries' if not present else 'partial' if uncovered else 'complete_for_xml'),
                codebook_sha256=hashlib.sha256(serialized).hexdigest(), source_basis=operands['source_basis'],
                official_codebook_verified=False)


def export(result):
    """Return XML bytes plus audit; do not recalculate or alter any result."""
    protocol = result.get('protocol') or {}
    # Historical reports reproduce their original export exactly; current
    # scope changes must not silently rewrite an accepted archived payload.
    snapshot = (protocol.get('enex') or {}).get('export', {})
    version = snapshot.get('version')
    if version == 'enex-observed-energie2026-draft-1':
        from . import penb_enex_legacy
        return penb_enex_legacy.export(result)
    if version is not None and version not in REPORTING_VERSIONS:
        raise ValueError('Neznámá verze uloženého exportu ENEX.')
    extended_reporting = version != PREVIOUS_VERSION
    current_reporting = version in (None, VERSION)
    data = protocol.get('metadata') or {}
    raw_metadata = data.get('enex_export')
    metadata = Metadata.model_validate(raw_metadata) if raw_metadata else None
    root = ET.Element('penb')
    emitted, omitted = [], []

    def omit(path, reason):
        omitted.append(dict(xml_path=path, reason=reason))

    def attributed_element(parent, tag, key, value, path, source):
        node = ET.SubElement(parent,tag,{key:value})
        if version in (None,VERSION,PREVIOUS_CONSTRUCTION_VERSION):
            emitted.append(dict(xml_path=path+'/@'+key,source=source))
        return node

    def text(parent, tag, value, *, source, attributes=None, precision=None):
        path = '/penb/' + tag if parent is root else tag
        if value is None:
            omit(path, 'Chybí doložený údaj nebo rozhodnutý výsledek; nula nebyla dosazena.')
            return None
        if precision is not None:
            if not math.isfinite(float(value)):
                raise ValueError('ENEX export odmítá nekonečné a NaN hodnoty: ' + tag)
            value = format(Decimal(str(value)).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP), 'f')
        node = ET.SubElement(parent, tag, attributes or {})
        node.text = str(value)
        emitted.append(dict(xml_path=path, source=source))
        return node

    def ventilation(node, zid, facts, use):
        path='/penb/zona['+zid+']/typVetracihoSystemu'
        if facts and facts.ventilation_type_code:
            attributed_element(node,'typVetracihoSystemu','typSystemu',facts.ventilation_type_code,path,
                'document_data.enex_export.zones.'+zid+'.ventilation_type_code')
        elif use.get('mechanical_ventilation') is False:
            attributed_element(node,'typVetracihoSystemu','typSystemu','Přirozené větrání',path,
                'configuration.zones.'+zid+'.mechanical_ventilation')
        else:
            omit(path, 'Číselník typů mechanického větrání není ověřen.')

    program = ET.SubElement(root, 'identProgramu')
    text(program, 'nazevProgramu', 'RE:BUILD / ' + (version or VERSION), source='local_exporter_identity')
    # Publisher contacts and specialist credentials are never copied from XML.
    created = result.get('created')
    processing_date = date.fromisoformat(created[:10]).isoformat() if created else None
    text(root, 'datumZprac', processing_date, source='result.created_date')
    for tag, attribute, value in [
        ('ucelZprac', 'ucel', metadata.purpose_code if metadata else None),
        ('typBudovy', 'typ', metadata.building_type_code if metadata else None)]:
        if value is None:
            omit('/penb/' + tag, 'Chybí explicitní kód; volný text nebyl automaticky převeden na neověřený číselník.')
        else:
            ET.SubElement(root, tag, {attribute: value})
            emitted.append(dict(xml_path='/penb/' + tag + '/@' + attribute, source='document_data.enex_export'))
    text(root, 'rokUvedeniProvozu', metadata.commissioning_year if metadata else None,
         source='document_data.enex_export.commissioning_year')
    geometry = protocol.get('geometry') or {}
    volume = geometry.get('external_conditioned_volume_m3', data.get('external_conditioned_volume_m3'))
    area = result['energy_reference_area_m2']
    if not math.isfinite(area) or area <= 0:
        raise ValueError('ENEX export vyžaduje kladnou energeticky vztažnou plochu.')
    envelope = result['envelope_actual']
    text(root, 'objemBudovy', volume, source='protocol.geometry.external_conditioned_volume_m3', precision=3)
    text(root, 'plochaObalkyBudovy', envelope['area_m2'], source='result.envelope_actual.area_m2', precision=3)
    text(root, 'energetickyVztaznaPlochaBudovy', area, source='result.energy_reference_area_m2', precision=3)
    text(root, 'objemovyFaktor', envelope['area_m2']/volume if volume else None,
         source='envelope_area / external_conditioned_volume', precision=2)

    systems = result['cases']['actual']['systems']

    def production_row(type_code, generated, used, exported, source):
        production = ET.SubElement(root, 'vyrobnaEnergie')
        ET.SubElement(production, 'vyrobnaEnergieTyp', typ=type_code)
        text(production, 'vyrobenaEnergie', generated, source=source, precision=1)
        text(production, 'podilVyrobeneEnergieUziteBudove', 100*used/generated, source=source, precision=1)
        text(production, 'podilVyrobeneEnergieDodaneMimoBudovu', 100*exported/generated, source=source, precision=1)

    def closed_production(generated, used, exported, non_epb):
        return (all(isinstance(value, (int, float)) and not isinstance(value, bool)
                    and math.isfinite(value) and value >= 0 for value in (generated, used, exported, non_epb))
                and generated > 0 and non_epb == 0
                and math.isclose(math.fsum((used, exported)), generated, rel_tol=1e-10, abs_tol=1e-8))

    pv = systems.get('photovoltaic_accounting') if extended_reporting else None
    if pv is not None:
        annual = (pv.get('calculation') or {}).get('annual') or {}
        generated = annual.get('pv_net_production_kwh')
        used = annual.get('pv_epb_kwh')
        exported = annual.get('grid_export_kwh')
        non_epb = annual.get('pv_non_epb_kwh')
        if closed_production(generated, used, exported, non_epb):
            production_row('Fotovoltaické panely - elektřina', generated, used, exported,
                           'cases.actual.systems.photovoltaic_accounting.calculation.annual')
        else:
            omit('/penb/vyrobnaEnergie', 'Chybí uzavřená roční bilance FVE mezi regulovanou spotřebou a fyzickým přetokem.')
    elif extended_reporting and systems.get('photovoltaic_battery_subsystem') is not None:
        omit('/penb/vyrobnaEnergie', 'Pro FVE s baterií není doložené mapování využití, přetoků a ztrát.')

    chp = systems.get('CHP_annual_physical') if extended_reporting else None
    if chp is not None:
        annual = chp.get('annual') or {}
        generated = annual.get('usable_NET_electricity_kwh')
        used = annual.get('EPB_self_use_kwh')
        exported = annual.get('physical_grid_export_kwh')
        if closed_production(generated, used, exported, annual.get('non_EPB_self_use_kwh')):
            production_row('Kogenerační jednotka - elektřina', generated, used, exported,
                           'cases.actual.systems.CHP_annual_physical.annual (netto elektřina)')
        else:
            omit('/penb/vyrobnaEnergie', 'Chybí uzavřená roční bilance netto elektřiny kogenerace pro regulovanou spotřebu a přetok.')
        audit = chp.get('audit') or {}
        service_heat = chp.get('annual_heat_by_service_kwh') or {}
        generated_heat = annual.get('useful_heat_output_kwh')
        if (audit.get('intervals') == 8760 and audit.get('no_heat_dump') is True
                and audit.get('no_heat_store') is True and service_heat
                and all(isinstance(value, (int, float)) and not isinstance(value, bool)
                        and math.isfinite(value) and value >= 0 for value in service_heat.values())
                and closed_production(generated_heat, math.fsum(service_heat.values()), 0., 0.)):
            production_row('Kogenerační jednotka - teplo', generated_heat, generated_heat, 0.,
                           'cases.actual.systems.CHP_annual_physical.annual.useful_heat_output_kwh')
        else:
            omit('/penb/vyrobnaEnergie', 'Chybí roční doklad o úplném využití užitečného tepla kogenerace ve službách budovy.')

    solar = systems.get('solar_thermal') if extended_reporting else None
    if solar is not None:
        mapping = metadata.solar_thermal_production if metadata else None
        annual = solar.get('annual') or {}
        inputs = solar.get('input') or {}
        credited = systems.get('carrier_end_uses_kwh', {}).get('onsite_solar_thermal', {})
        services = ('heating', 'dhw')
        rows = solar.get('hourly', ())
        hourly_output_verified = version == PREVIOUS_SOLAR_VERSION
        if (version != PREVIOUS_SOLAR_VERSION and isinstance(rows, (list, tuple)) and len(rows) == 8760
                and all(isinstance(row, dict) and row.get('hour_of_year') == hour
                        for hour, row in enumerate(rows, 1))):
            hourly_output_verified = True
            for service in services:
                key = service+'_kwh'
                values = [row.get(key) for row in rows]
                total = annual.get(key)
                if (not isinstance(total, Real) or isinstance(total, bool) or not math.isfinite(total)
                        or any(not isinstance(value, Real) or isinstance(value, bool)
                               or not math.isfinite(value) or value < 0 for value in values)
                        or not isinstance(credited.get(service), Real) or isinstance(credited[service], bool)
                        or not math.isclose(math.fsum(values), total, rel_tol=1e-10, abs_tol=1e-8)):
                    hourly_output_verified = False
                    break
        storage_boundary_verified = inputs.get('cold_start_boundary_basis') is None
        storage_error = None
        if (not storage_boundary_verified and version in (None, VERSION, PREVIOUS_CONSTRUCTION_VERSION,
                PREVIOUS_PRESSURE_VERSION, PREVIOUS_EQUIPMENT_VERSION) and mapping is not None
                and hourly_output_verified and inputs.get('method_a_store') is None):
            from .penb_solar_reporting import installation
            try:
                installation(systems)
            except (ValueError, KeyError, TypeError, ArithmeticError) as error:
                storage_error = str(error)
            else:
                storage_boundary_verified = True
        if (mapping is not None and inputs and inputs.get('method_a_store') is None
                and storage_boundary_verified
                and hourly_output_verified and len(rows) == 8760
                and all(isinstance(annual.get(key+'_kwh'), (int, float))
                        and math.isfinite(annual[key+'_kwh']) and annual[key+'_kwh'] >= 0
                        and key in credited and math.isclose(annual[key+'_kwh'], credited[key],
                                                           rel_tol=1e-10, abs_tol=1e-8)
                        for key in services)
                and (useful := math.fsum(annual[key+'_kwh'] for key in services)) > 0):
            production_row(mapping.type_code, useful, useful, 0.,
                           ('cases.actual.systems.solar_thermal.annual H/TV; document_data.enex_export.solar_thermal_production'
                            if version == PREVIOUS_SOLAR_VERSION else
                            'cases.actual.systems.solar_thermal.hourly and annual H/TV; document_data.enex_export.solar_thermal_production'))
        elif version != PREVIOUS_SOLAR_VERSION and mapping is not None and not hourly_output_verified:
            omit('/penb/vyrobnaEnergie', 'Solární termika nemá shodné hodinové a roční výstupy H/TV nebo přiřazení energonositele.')
        elif storage_error is not None:
            omit('/penb/vyrobnaEnergie', 'Solární zásobník se studeným startem nemá ověřenou změnu zásoby: '+storage_error)
        else:
            omit('/penb/vyrobnaEnergie', 'Solární termika vyžaduje doložený kód ENEX a shodnou roční bilanci výstupu samostatného solárního zásobníku.')

    config = result.get('configuration') or {}
    zone_ids={z['zone_id'] for z in result.get('zones',[])}
    element_ids={e['id'] for e in envelope.get('elements',[])}
    if metadata and (set(metadata.zones)-zone_ids or
            set(metadata.construction_type_codes)-element_ids or
            set(metadata.construction_in_calculation)-element_ids):
        raise ValueError('ENEX metadata odkazují na neexistující zónu nebo konstrukci.')
    seasonal_reporting = metadata is not None and any(isinstance(source, SeasonalHeatPumpGenerator)
        for facts in metadata.zones.values() for source in [*(facts.heating_sources or ()), *(facts.dhw_sources or ())])
    source_bindings = {}
    if seasonal_reporting:
        if not current_reporting:
            raise ValueError('Historická verze ENEX nepodporuje výslovný sezonní faktor TČ.')
        from .penb_equipment_metadata import source_rows
        try:
            source_bindings = {row['binding_id']: row for row in source_rows(config, data.get('equipment_metadata') or {})}
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError('Sezonní faktor TČ pro ENEX vyžaduje úplný podklad aktivních zdrojů výpočtu.') from error

    def seasonal_factor(source, service, use):
        binding = source_bindings.get(source.calculation_binding_id, {})
        factor = binding.get('generation_factors', {}).get(service)
        if (binding.get('kind')=='heat_pump' and binding.get('carrier')=='electricity'
                and binding.get('generation_factor_origins', {}).get(service)=='source_bound_seasonal_heat_pump'
                and (service!='heating' or use.get('heating_enabled'))
                and factor is not None and math.isclose(factor,source.seasonal_heat_pump_factor,rel_tol=1e-10,abs_tol=1e-10)):
            return factor
    for zone in result.get('zones', []):
        zid = zone['zone_id']
        node = ET.SubElement(root, 'zona', nazev=zone['name'])
        facts=metadata.zones.get(zid) if metadata else None
        use = config.get('zones', {}).get(zid, {})
        n50 = facts.envelope_n50_h_1 if facts else None
        path = '/penb/zona['+zid+']/@hodnPruvzdObalkyBudovy'
        pressure = use.get('pressure_infiltration') if version in (None, VERSION, PREVIOUS_CONSTRUCTION_VERSION,
            PREVIOUS_PRESSURE_VERSION) else None
        if pressure is not None:
            from .penb_pressure_airflow import ThermalEnvelope

            physical = ThermalEnvelope.model_validate(pressure).envelope.n50_air_changes_h
            if n50 is not None and not math.isclose(n50, physical, rel_tol=0., abs_tol=1e-9):
                omit(path, 'Doložené n50 v ENEX se liší od n50 použitého v tlakové bilanci zóny.')
                n50 = None
            else:
                n50 = physical
                emitted.append(dict(xml_path=path,
                    source='configuration.zones.'+zid+'.pressure_infiltration.envelope.n50_air_changes_h'))
        if n50 is not None:
            node.set('hodnPruvzdObalkyBudovy', str(n50))
        else:
            if pressure is None:
                omit(path, 'Chybí doložené n50 v1/h při50Pa; provozní infiltrace nebyla dosazena.')
        for element in envelope.get('elements', []):
            if element.get('zone_id') != zid:
                continue
            eid = element['id']
            construction = ET.SubElement(node, 'konstrukceObalky',
                nazevKonstrukce=element.get('construction', eid))
            text(construction, 'plochaKonstrukce', element['area_m2'], source='envelope.elements.'+eid+'.area_m2', precision=3)
            if current_reporting and element.get('boundary')=='Ground':
                u = element.get('u_w_m2k')
                if u is None:
                    omit('/penb/zona['+zid+']/konstrukceObalky['+eid+']/soucinitelProstupuTepla',
                         'Chybí U samotné konstrukce na zemině; ekvivalentní U_g nebylo dosazeno.')
                elif isinstance(u, bool) or not isinstance(u, Real) or not math.isfinite(u) or u<=0:
                    raise ValueError(f'Konstrukce na zemině {eid} má neplatné U pro export ENEX.')
                else:
                    text(construction, 'soucinitelProstupuTepla', u,
                         source='envelope.elements.'+eid+'.u_w_m2k', precision=6)
            else:
                text(construction, 'soucinitelProstupuTepla', element['u_assessed_w_m2k'],
                     source='envelope.elements.'+eid+'.u_assessed_w_m2k', precision=6)
            code = metadata.construction_type_codes.get(eid) if metadata else None
            text(construction, 'typKonstrukce', code, source='document_data.enex_export.construction_type_codes.'+eid)
            if metadata and eid in metadata.construction_in_calculation:
                construction.set('konstrukceVstupujeDoVypoctu','Ano' if metadata.construction_in_calculation[eid] else 'Ne')
            else:
                omit('/penb/zona['+zid+']/konstrukceObalky['+eid+']/@konstrukceVstupujeDoVypoctu',
                     'Chybí výslovný vykazovací atribut; cizí hodnota nebyla převzata.')
            construction_id = element.get('construction', eid)
            assembly = config.get('constructions', {}).get(construction_id, {}).get('assembly')
            if extended_reporting and assembly:
                from .penb_constructions import Assembly
                parsed = Assembly.model_validate(assembly)
                sections = parsed.sections
                if parsed.tapered_layer is None and len(sections) == 1 and all(
                    layer.thickness_m is not None and sections[0].materials[layer.id].conductivity_w_mk is not None
                    for layer in parsed.layers
                ):
                    stack = ET.SubElement(construction, 'skladbaKonstrukce')
                    for layer in parsed.layers:
                        material = sections[0].materials[layer.id]
                        layer_node = ET.SubElement(stack, 'vrstva', nazev=material.name)
                        prefix = 'configuration.constructions.'+construction_id+'.assembly'
                        text(layer_node, 'tloustka', Decimal(str(layer.thickness_m))*1000,
                             source=prefix+'.layers.'+layer.id+'.thickness_m × 1000', precision=2)
                        text(layer_node, 'soucTepVodivosti', material.conductivity_w_mk,
                             source=prefix+'.sections.'+sections[0].id+'.materials.'+layer.id, precision=4)
                else:
                    omit('/penb/zona['+zid+']/konstrukceObalky['+eid+']/skladbaKonstrukce',
                         'Pozorovaný formát vrstev nepokrývá spád, paralelní cesty ani vrstvy zadané tepelným odporem.')
        if not current_reporting:
            ventilation(node,zid,facts,use)
        for name,tag,power_tag,eta_tag in [
                ('heating','typZdrojeTepla','jmenovityTepelnyVykon','ucinnostVyrobyTepla'),
                ('dhw','typZdrojeTeplaTepleVody','jmenovityPrikon','ucinnostZdrojeTepla')]:
            records=getattr(facts,name+'_sources') if facts else None
            if records is None:
                omit('/penb/zona['+zid+']/'+tag,'Chybí zdrojově doložená vykazovací data zdrojů; roční energie ani COP nenahrazují příkon nebo výkon.')
            else:
                factors = {source.id: seasonal_factor(source, name, use)
                           for source in records if isinstance(source, SeasonalHeatPumpGenerator)}
                if None in factors.values():
                    omit('/penb/zona['+zid+']/'+tag, 'Sezonní faktor TČ pro ENEX nesouhlasí s aktivním zdrojem a službou výpočtu.')
                    continue
                for source in records:
                    generator_path='/penb/zona['+zid+']/'+tag+'['+source.id+']'
                    generator_source='document_data.enex_export.zones.'+zid+'.'+name+'_sources.'+source.id
                    source_path='document_data.enex_export.zones.'+zid+'.'+name+'.'+source.id
                    if isinstance(source, SeasonalHeatPumpGenerator):
                        efficiency = Decimal(str(factors[source.id]))*100
                        efficiency_source = f'configuration.{source.calculation_binding_id}.seasonal_heat_pump.{name} × 100'
                    else:
                        efficiency = source.efficiency_percent
                        efficiency_source = source_path
                    target=attributed_element(node,tag,'typZdroje',source.type_code,generator_path,generator_source+'.type_code')
                    text(target,power_tag,source.nominal_power_kw,source=source_path,precision=6)
                    text(target,eta_tag,efficiency,source=efficiency_source,precision=6)
                    text(target,'pokrytiDilciPotrebyEnergie',source.coverage_percent,source=source_path,precision=1)
                    attributed_element(target,'energonositelZdroje','energonositel',source.carrier_code,
                        generator_path+'/energonositelZdroje',generator_source+'.carrier_code')
        if current_reporting:
            ventilation(node,zid,facts,use)
        text(node,'upravaVlhkostiVzduchu',int(facts.humidity_control_present) if facts and facts.humidity_control_present is not None else None,
             source='document_data.enex_export.zones.'+zid+'.humidity_control_present')
        lighting_power = facts.installed_lighting_input_kw if facts else None
        lighting_source = 'document_data.enex_export.zones.'+zid+'.installed_lighting_input_kw'
        if version in (None, VERSION, PREVIOUS_CONSTRUCTION_VERSION, PREVIOUS_PRESSURE_VERSION, PREVIOUS_EQUIPMENT_VERSION):
            from .penb_equipment_metadata import LightingMetadata

            lighting_record = ((data.get('equipment_metadata') or {}).get('lighting') or {}).get(zid)
            if lighting_record is not None:
                documented_power = LightingMetadata.model_validate(lighting_record).installed_input_kw
                if lighting_power is None and documented_power is not None:
                    lighting_power = documented_power
                    lighting_source = 'document_data.equipment_metadata.lighting.'+zid+'.installed_input_kw'
                elif (lighting_power is not None and documented_power is not None
                      and not math.isclose(lighting_power, documented_power, rel_tol=0., abs_tol=1e-9)):
                    omit('/penb/zona['+zid+']/osvetleniCelkovyPrikon',
                         'Dva doložené údaje o instalovaném příkonu osvětlení si odporují.')
                    continue
        text(node,'osvetleniCelkovyPrikon',lighting_power,source=lighting_source,precision=3)

    indicators = result['indicators']['actual']
    for tag, key, side, precision in [
        ('celkovaDodanaEnergie', 'delivered', 'actual', 0),
        ('celkovaDodanaEnergieRef', 'delivered', 'reference', 0),
        ('neobnovitelnaPrimarniEnergie', 'nonrenewable_primary', 'actual', 0),
        ('neobnovitelnaPrimarniEnergieRef', 'nonrenewable_primary', 'reference', 0),
        ('soucinitelProstupuTepla', 'mean_u', 'actual', 2),
        ('soucinitelProstupuTeplaRef', 'mean_u', 'reference', 2),
        ('vytapeni', 'heating', 'actual', 0), ('chlazeni','cooling','actual',0),
        ('vetrani','ventilation','actual',0),('uprVlhkosti','humidity','actual',0),
        ('teplaVoda', 'dhw', 'actual', 0),('osvetleni','lighting','actual',0)]:
        entry = indicators.get(key) or {}
        classification = entry.get('energy_class') if side == 'actual' else None
        attributes = {'zatrideni': classification} if classification in {'A','B','C','D','E','F','G'} else None
        text(root, tag, entry.get(side), source='result.indicators.actual.'+key+'.'+side,
             attributes=attributes, precision=precision)
    for tag, case in [('mernaPotrebaTeplaVyt', 'actual'), ('mernaPotrebaTeplaVytRef', 'reference')]:
        need = result.get('cases', {}).get(case, {}).get('thermal', {}).get('annual_heating_need_kwh')
        text(root, tag, need/area if need is not None else None,
             source='result.cases.'+case+'.thermal.annual_heating_need_kwh / EVP', precision=1)

    carriers = systems.get('carriers', {})
    # Only these two literal codes are attested by the native sample.
    known_codes = {'gas': 'Zemní plyn', 'electricity': 'Elektřina'}
    if metadata:known_codes.update(metadata.carrier_codes)
    unknown = [key for key, value in carriers.items() if value != 0 and key not in known_codes]
    total = systems['annual_delivered_kwh']
    if any(not math.isfinite(v) or v < 0 for v in carriers.values()):
        raise ValueError('Neplatná roční energie energonositele pro ENEX.')
    if not unknown and total > 0 and math.isclose(math.fsum(carriers.values()), total, rel_tol=1e-9, abs_tol=1e-7):
        shares = ET.SubElement(root, 'podilEnergonositeluDodaneEnergii')
        entries = {}
        for carrier, value in sorted(carriers.items()):
            if value:
                code = known_codes[carrier]
                # Old packages retain their exact field layout. Current
                # packages combine explicitly mapped aliases before rounding.
                key = (code, None if extended_reporting else carrier)
                entries.setdefault(key, []).append(carrier)
        for (code, _), keys in entries.items():
            value = math.fsum(carriers[key] for key in keys)
            operands = ['systems.carriers.'+key for key in keys]
            numerator = operands[0] if len(operands) == 1 else '('+' + '.join(operands)+')'
            text(shares, 'energonositelPodil', 100*value/total,
                 source='100 * '+numerator+' / systems.annual_delivered_kwh',
                 attributes={'energonositel': code}, precision=2)
    else:
        omit('/penb/podilEnergonositeluDodaneEnergii', 'Neověřený číselník/rozsah energonositelů nebo nulová energie; podíly nebyly přenormalizovány: '+', '.join(unknown))
    # A working requirement outcome must not masquerade as a legal verdict.
    omit('/penb/splneniVyhlasky', 'Pracovní výpočet nebyl označen právním výrokem Ano ani Ne; normová přejímka se nesmí odvodit z exportu XML.')
    ET.indent(root, space='  ')
    xml = ET.tostring(root, encoding='utf-8', xml_declaration=True) + b'\n'
    try:ET.fromstring(xml)
    except ET.ParseError as exc:raise ValueError('ENEX export obsahuje znak nepřípustný v XML.') from exc
    export_contract = contract()
    export_contract.pop('local_codebook_categories')
    if not current_reporting:
        definitions = export_contract['metadata_schema']['$defs']
        definitions.pop('SeasonalHeatPumpGenerator')
        for field in ('heating_sources', 'dhw_sources'):
            definitions['Zone']['properties'][field]['anyOf'][0]['items']={'$ref': '#/$defs/Generator'}
    if not extended_reporting:
        export_contract['version'] = PREVIOUS_VERSION
        schema = export_contract['metadata_schema']
        schema['properties'].pop('solar_thermal_production')
        schema['$defs'].pop('SolarThermalProductionMapping')
    elif version in REPORTING_VERSIONS[1:]:
        export_contract['version'] = version
    audit = dict(**export_contract, xml_sha256=hashlib.sha256(xml).hexdigest(),
        emitted_fields=emitted, omitted_fields=omitted, complete_payload=False,
        specific_energy_unit='kWh/(m2.year)', reference_binding='classification_indicators_not_requirement_reference',
        classifications_are_provisional=True, numerical_source='own_assessment_only',
        portal_submission='TODO_deferred_by_user',
        project_id=result.get('project_id'), configuration_sha256=result.get('configuration_sha256'))
    return xml, audit


def validate_local_xsd_files(xml, xsd_path, dependency_names=(), *, codebook=None):
    from pathlib import PurePosixPath

    directory=xsd_path.parent.resolve()
    dependencies={}
    for name in dependency_names:
        relative=PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts or relative.as_posix()!=name or name in dependencies:
            raise ValueError('Závislost XSD musí mít jedinečnou relativní cestu v adresáři balíčku.')
        path=(directory/name).resolve()
        if not path.is_relative_to(directory):
            raise ValueError('Závislost XSD nesmí odkazovat mimo adresář balíčku.')
        dependencies[name]=path.read_bytes()
    return validate_local_xsd(xml, xsd_path.read_bytes(), dependencies=dependencies,
                              entry_name=xsd_path.name, codebook=codebook)


def main(argv=None):
    """Validate an already exported ENEX XML locally."""
    import argparse
    import json
    from pathlib import Path

    cli = argparse.ArgumentParser(description='Místní kontrola exportu PENB proti dodanému XSD.')
    cli.add_argument('xml', type=Path, help='Vyexportovaný soubor enex-draft.xml')
    cli.add_argument('xsd', type=Path, help='Vstupní soubor schématu XSD')
    cli.add_argument('--dependency', action='append', default=[], metavar='RELATIVE_XSD',
                     help='Závislé XSD relativně k adresáři vstupního XSD. Lze uvést vícekrát.')
    cli.add_argument('--codebook', type=Path, help='Volitelný místní číselník v JSON.')
    args = cli.parse_args(argv)
    try:
        codes = LocalCodebook.model_validate_json(args.codebook.read_bytes()) if args.codebook else None
        receipt = validate_local_xsd_files(args.xml.read_bytes(),args.xsd,args.dependency, codebook=codes)
    except (OSError, ValueError) as error:
        print(json.dumps({'valid': None, 'official_schema_verified': False, 'error': str(error)}, ensure_ascii=False))
        return 2
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0 if receipt['valid'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
