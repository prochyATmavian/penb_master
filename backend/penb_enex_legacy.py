"""Local ENEX draft in the structure observed in Energie 2026 LT.

This is deliberately not an XSD implementation or a submission client. Values
come from our assessment, never from the vendor sample. Unknown codebook and
nameplate fields are omitted and listed in a separate, reproducible audit.
"""
import hashlib
import math
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from xml.etree import ElementTree as ET
from pydantic import Field
from .models import Model
from .penb_normative import Basis

VERSION = 'enex-observed-energie2026-draft-1'
SOURCE_SHA256 = 'c788194d56db993b9fb21b622b9186fb00d093b0b0436a7e40a39a8f1b28ffb0'
SOURCE_LOCATOR = 'Energie 2026.0 LT / BG27_DataProENEX.xml / 2026-10-25'


class Metadata(Model):
    source_basis: Basis
    purpose_code: str | None = Field(default=None, min_length=1, max_length=200)
    building_type_code: str | None = Field(default=None, min_length=1, max_length=200)
    commissioning_year: int | None = Field(default=None, ge=1, le=9999)
    # Explicit code mappings are hypotheses until the official codebook is read.
    construction_type_codes: dict[str, str] = Field(default_factory=dict, max_length=10000)


def contract():
    return dict(version=VERSION, xml_adapter_implemented=True,
        export_file='enex-draft.xml', audit_file='enex-export-audit.json',
        format='observed_energie2026_xml_draft', metadata_schema=Metadata.model_json_schema(),
        source=dict(locator=SOURCE_LOCATOR, sha256=SOURCE_SHA256),
        xsd_validation_performed=False, official_import_test_performed=False,
        official_codebook_verified=False, can_submit=False, can_issue=False,
        development_blocking=False, verification_status='TODO_deferred_by_user',
        todo=['Obtain current XSD and codebooks; verify required fields, units and cardinalities.',
              'Complete source/nameplate and installed-lighting mappings from explicit inputs.',
              'Verify reference-field semantics and perform an authorized test import.'])


def export(result):
    """Return XML bytes plus audit; do not recalculate or alter any result."""
    protocol = result.get('protocol') or {}
    data = protocol.get('metadata') or {}
    raw_metadata = data.get('enex_export')
    metadata = Metadata.model_validate(raw_metadata) if raw_metadata else None
    root = ET.Element('penb')
    emitted, omitted = [], []

    def omit(path, reason):
        omitted.append(dict(xml_path=path, reason=reason))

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

    program = ET.SubElement(root, 'identProgramu')
    text(program, 'nazevProgramu', 'RE:BUILD / ' + VERSION, source='local_exporter_identity')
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

    config = result.get('configuration') or {}
    for zone in result.get('zones', []):
        zid = zone['zone_id']
        node = ET.SubElement(root, 'zona', nazev=zone['name'])
        omit('/penb/zona['+zid+']/@hodnPruvzdObalkyBudovy', 'Průvzdušnost obálky není totéž co provozní infiltrace; chybí ověřená veličina a jednotka.')
        for element in envelope.get('elements', []):
            if element.get('zone_id') != zid:
                continue
            eid = element['id']
            construction = ET.SubElement(node, 'konstrukceObalky',
                nazevKonstrukce=element.get('construction', eid))
            text(construction, 'plochaKonstrukce', element['area_m2'], source='envelope.elements.'+eid+'.area_m2', precision=3)
            text(construction, 'soucinitelProstupuTepla', element['u_assessed_w_m2k'],
                 source='envelope.elements.'+eid+'.u_assessed_w_m2k', precision=6)
            code = metadata.construction_type_codes.get(eid) if metadata else None
            text(construction, 'typKonstrukce', code, source='document_data.enex_export.construction_type_codes.'+eid)
            omit('/penb/zona['+zid+']/konstrukceObalky['+eid+']/@konstrukceVstupujeDoVypoctu',
                 'Význam atributu nebyl potvrzen; hodnota Ne z cizího vzorku nebyla převzata.')
        use = config.get('zones', {}).get(zid, {})
        if use.get('mechanical_ventilation') is False:
            ET.SubElement(node, 'typVetracihoSystemu', typSystemu='Přirozené větrání')
        else:
            omit('/penb/zona['+zid+']/typVetracihoSystemu', 'Číselník typů mechanického větrání není ověřen.')
        for missing in ['typZdrojeTepla', 'typZdrojeTeplaTepleVody', 'upravaVlhkostiVzduchu', 'osvetleniCelkovyPrikon']:
            omit('/penb/zona['+zid+']/'+missing,
                 'TODO mapování doložených soustav a jmenovitých údajů; COP, roční energie ani nepřítomnost pole nenahrazují tento údaj.')

    indicators = result['indicators']['actual']
    for tag, key, side, precision in [
        ('celkovaDodanaEnergie', 'delivered', 'actual', 0),
        ('celkovaDodanaEnergieRef', 'delivered', 'reference', 0),
        ('neobnovitelnaPrimarniEnergie', 'nonrenewable_primary', 'actual', 0),
        ('neobnovitelnaPrimarniEnergieRef', 'nonrenewable_primary', 'reference', 0),
        ('soucinitelProstupuTepla', 'mean_u', 'actual', 2),
        ('soucinitelProstupuTeplaRef', 'mean_u', 'reference', 2),
        ('vytapeni', 'heating', 'actual', 0), ('teplaVoda', 'dhw', 'actual', 0)]:
        entry = indicators.get(key) or {}
        classification = entry.get('energy_class') if side == 'actual' else None
        attributes = {'zatrideni': classification} if classification in {'A','B','C','D','E','F','G'} else None
        text(root, tag, entry.get(side), source='result.indicators.actual.'+key+'.'+side,
             attributes=attributes, precision=precision)
    for tag, case in [('mernaPotrebaTeplaVyt', 'actual'), ('mernaPotrebaTeplaVytRef', 'reference')]:
        need = result.get('cases', {}).get(case, {}).get('thermal', {}).get('annual_heating_need_kwh')
        text(root, tag, need/area if need is not None else None,
             source='result.cases.'+case+'.thermal.annual_heating_need_kwh / EVP', precision=1)

    systems = result['cases']['actual']['systems']
    carriers = systems.get('carriers', {})
    # Only these two literal codes are attested by the native sample.
    known_codes = {'gas': 'Zemní plyn', 'electricity': 'Elektřina'}
    unknown = [key for key, value in carriers.items() if value != 0 and key not in known_codes]
    total = systems['annual_delivered_kwh']
    if any(not math.isfinite(v) or v < 0 for v in carriers.values()):
        raise ValueError('Neplatná roční energie energonositele pro ENEX.')
    if not unknown and total > 0 and math.isclose(math.fsum(carriers.values()), total, rel_tol=1e-9, abs_tol=1e-7):
        shares = ET.SubElement(root, 'podilEnergonositeluDodaneEnergii')
        for carrier, value in sorted(carriers.items()):
            if value:
                text(shares, 'energonositelPodil', 100*value/total,
                     source='100 * systems.carriers.'+carrier+' / systems.annual_delivered_kwh',
                     attributes={'energonositel': known_codes[carrier]}, precision=2)
    else:
        omit('/penb/podilEnergonositeluDodaneEnergii', 'Neověřený číselník/rozsah energonositelů nebo nulová energie; podíly nebyly přenormalizovány: '+', '.join(unknown))
    # A working requirement outcome must not masquerade as a legal verdict.
    omit('/penb/splneniVyhlasky', 'Normová přejímka a kódování výsledku jsou TODO; pracovní výsledek nebyl označen Ano ani Ne.')
    ET.indent(root, space='  ')
    xml = ET.tostring(root, encoding='utf-8', xml_declaration=True) + b'\n'
    try:ET.fromstring(xml)
    except ET.ParseError as exc:raise ValueError('ENEX export obsahuje znak nepřípustný v XML.') from exc
    audit = dict(**contract(), xml_sha256=hashlib.sha256(xml).hexdigest(),
        emitted_fields=emitted, omitted_fields=omitted, complete_payload=False,
        specific_energy_unit='kWh/(m2.year)', reference_binding='classification_indicators_not_requirement_reference',
        classifications_are_provisional=True, numerical_source='own_assessment_only',
        project_id=result.get('project_id'), configuration_sha256=result.get('configuration_sha256'))
    return xml, audit
