"""Add source-backed, explicitly incomplete assemblies to the exterior gbXML."""
import hashlib
import json
import zipfile
from pathlib import Path

from lxml import etree as E

from backend.penb_exchange import NS, SCHEMA, node

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/gbxml/hasicska-zbrojnice-vranov'
EVIDENCE = ROOT / 'artifacts/vranov-gbxml-materials-2026-11-17'
N = {'g': NS}


def geometry_signature(tree):
    return hashlib.sha256(json.dumps([
        E.tostring(x, method='c14n').decode()
        for x in tree.xpath('//g:Surface/g:PlanarGeometry|//g:Space/g:PlanarGeometry|//g:ShellGeometry', namespaces=N)
    ], ensure_ascii=False).encode()).hexdigest()


def main():
    original = OUT / 'hasicska-zbrojnice-vranov-pracovni-obalka.gbxml'
    parser = E.XMLParser(resolve_entities=False, no_network=True)
    tree = E.parse(str(original), parser)
    root = tree.getroot()
    before_geometry = geometry_signature(tree)
    before_surface_ids = tree.xpath('//g:Surface/@id', namespaces=N)
    facts = json.loads((EVIDENCE / 'extracted-facts.json').read_text())
    audit = dict(scope='working_exterior_with_source_backed_partial_assemblies',
        geometry_revision=46, material_evidence_project_revision=57,
        geometry_modified=False, project_geometry_modified=False,
        source_pdf_sha256='1ab5f4f70f7083e8edd221d9d0449a0dffe503eeb291a812a2b61688566e3a5b',
        source_pdf_reviewed_pages=[2, 7, 8, 9], source_pdf_used_section='2 – Hasičská zbrojnice',
        school_roof_layers_used=False, sources=facts, constructions={}, assignments={},
        attic=dict(heated=False, accessible=False, separately_modeled=False,
            reason='Spodní hranice půdy není zaměřená; prostřední geometrický sektor není celý nevytápěnou zónou.'),
        sloping_roof_insulation=dict(material='skelná vata', position='sloping_roof',
            status='estimated', thickness_m=None, presence_basis='Uživatel: měla by tam být',
            position_basis='Uživatel následně: Ve šikminách střechy'),
        garage_gate_insulation=dict(present=True, material=None, thickness_m=None))

    def material_layer(key, name, thickness=None, description=''):
        material = node(root, 'Material', id='material_' + key)
        node(material, 'Name', name)
        node(material, 'Description', description + ' Tepelná vodivost, hustota a měrná kapacita nejsou doložené a nebyly doplněny odhadem.')
        if thickness is not None:
            node(material, 'Thickness', f'{thickness:.6f}', unit='Meters')
        layer = node(root, 'Layer', id='layer_' + key)
        node(layer, 'Name', name)
        node(layer, 'MaterialId', materialIdRef='material_' + key)
        return 'layer_' + key

    def construction(cid, name, description, layers):
        found = tree.xpath('//g:Construction[@id="' + cid + '"]', namespaces=N)
        if found:
            root.remove(found[0])
        con = node(root, 'Construction', id=cid, constructionIsSchematic='true')
        node(con, 'Name', name)
        node(con, 'Description', description)
        for layer in layers:
            node(con, 'LayerId', layerIdRef=layer)
        audit['constructions'][cid] = dict(name=name, description=description,
            layer_order='exterior_to_interior', layer_ids=layers, u_w_m2k=None,
            complete_for_energy_simulation=False)
        return cid

    brick = material_layer('brick_300', 'Cihelné zdivo bez zateplení – 300 mm', .3,
        'Zdroj: uživatel17.11.2026. Druh cihel a malty není určen; omítky stěn nejsou doložené.')
    wall_id = construction('construction_wall', 'Nezateplené cihelné zdivo 300 mm',
        'Uživatel: cihla300 mm bez zateplení. Jde o jádro zdiva, nikoli potvrzenou kompletní skladbu včetně omítek. U neznámé.', [brick])
    gravel = material_layer('roof_gravel_80', 'Kačírek – 80 mm', .08, 'Statický posudek11/2023, hasička, str.7, tabulka2.ZS.')
    insulation = material_layer('roof_insulation_200', 'Tepelná izolace – 200 mm, druh neuveden', .2,
        'Posudek str.7 uvádí pouze TI; EPS, minerální vata ani jiný konkrétní materiál tím není doložen.')
    vapour = material_layer('roof_vapour_unknown', 'Parozábrana – tloušťka neuvedena',
        description='Posudek str.7 uvádí parozábranu bez materiálu a tloušťky; její poloha vůči panelu je pracovní interpretace.')
    panel = material_layer('spiroll_200', 'Předpjatý stropní panel SPIROLL – 200 mm', .2,
        'Posudek str.7–8, SPIROLL h=200 mm, SPG20097. Dutiny ani efektivní tepelný odpor nejsou specifikované; nejde o homogenní plný beton200 mm.')
    plaster = material_layer('roof_plaster_10', 'Omítka – 10 mm', .01, 'Posudek str.7, tabulka2.ZS; typ omítky neuveden.')
    flat_id = construction('construction_roof_flat', 'Plochá střecha hasičky – částečná doložená skladba',
        'Zdroj: statický posudek11/2023, str.7–8. Vrstvy zvenku: kačírek80 mm, TI200 mm, parozábrana, SPIROLL200 mm, omítka10 mm. '
        'Seznam a čtyři tloušťky jsou doložené; pořadí parozábrany vůči nosnému panelu je interpretační a není ověřené řezem. '
        'Hydroizolace není v posudku specifikovaná. Součet známých tlouštěk490 mm není doloženou celkovou tloušťkou střechy. U neznámé.',
        [gravel, insulation, vapour, panel, plaster])
    tiles = material_layer('ceramic_tiles_unknown', 'Keramická střešní taška – tloušťka neuvedena',
        description='Posudek str.9 uvádí keramickou tašku a plošné stálé zatížení0,45 kN/m²; zatížení se nepřevádí na tepelnou tloušťku.')
    gable_vapour = material_layer('gable_vapour_assumed', 'Předpokládaná parotěsnicí fólie – tloušťka neznámá',
        description='Uživatel17.11.2026: měla by tam být parotěsnicí fólie a pod ní skelná vata. Neověřený předpoklad, nikoli zjištění statického posudku; přesná rovina a provedení nejsou doložené.')
    glass_wool = material_layer('gable_glass_wool_assumed', 'Předpokládaná skelná vata ve šikminách – tloušťka neznámá',
        description='Uživatel upřesnil polohu ve šikminách střechy. Přítomnost a skladba jsou předpoklad podle formulace měla by. Nejde o200 mm izolace z posudku plochých střech.')
    gable_id = construction('construction_roof_gable', 'Sedlová střecha – keramické tašky na dřevěném krovu',
        'Posudek str.2 a9: dřevěný krov, krokve80×180 mm, světlý rozpon4,7 m; keramická taška. '
        'Krokve jsou diskrétní nosníky, nikoli souvislá dřevěná vrstva180 mm. Jejich rozměry jsou v tomto popisu, nikoli ve falešném homogenním Layer. '
        'Pod střechou je podle uživatele nevytápěná nepřístupná půda. Uživatel předpokládá parotěsnicí fólii a pod ní skelnou vatu a upřesnil vatu ve šikminách. '
        'Fólie/vata jsou pracovní předpoklad; jejich uvedení jako Layer nepotvrzuje skutečné provedení. Latě, další membrány, tloušťky, podhled a přesná spodní hranice půdy nejsou doložené. '
        'Seznam vrstev je neúplný; U neznámé.', [tiles, gable_vapour, glass_wool])
    metal = material_layer('garage_metal_unknown', 'Plech garážových vrat – tloušťka neuvedena',
        description='Uživatel: standardní plechová garážová vrata; následně potvrzené zateplení. Kov, profil a síla plechu nejsou určené.')
    gate_insulation = material_layer('garage_insulation_unknown', 'Tepelná izolace garážových vrat – materiál a tloušťka neznámé',
        description='Existenci zateplení výslovně potvrdil uživatel. Druh izolace, tloušťka ani povrchové vrstvy nejsou doložené; PUR/PIR ani jiný výrobek není automaticky dosazen.')
    gate_id = construction('construction_garage_gate', 'Zateplená plechová garážová vrata',
        'Plechový charakter a existence zateplení jsou potvrzené uživatelem. Seznam kov/izolace je schematický; úplné pořadí opláštění, U, typ izolace a tloušťky nejsou známé.', [metal, gate_insulation])
    entry_id = construction('construction_glazed_entry', 'Prosklené vchodové dveře',
        'Prosklení potvrzené uživatelem. Materiál rámu, počet skel, poměr prosklení a Ud neuvedeny; trojskla oken se nepřenášejí na dveře.', [])
    balcony_id = construction('construction_glazed_balcony', 'Prosklené balkonové dveře – podle dřívější fotografie',
        'Prosklení z původního fasádního receptu, nikoli nové tvrzení uživatele o skladbě. Počet tabulí, rám a U neznámé.', [])
    for old in tree.xpath('//g:Construction[@id="construction_roof"]', namespaces=N):
        root.remove(old)

    win = node(root, 'WindowType', id='window_triple_plastic', windowTypeIsSchematic='true')
    node(win, 'Name', 'Izolační trojsklo v plastovém rámu')
    node(win, 'Description', 'Zdroj: uživatel17.11.2026. Tři tabule a plastový rám jsou doložené; tloušťky, mezery, plyn, povlaky, Ug, Uw a g nejsou určené.')
    frame = node(win, 'Frame', id='frame_plastic', type='Vinyl')
    node(frame, 'Name', 'Plastový rám')
    node(frame, 'Description', 'Plastový rám podle uživatele; Vinyl je obecná kategorie gbXML, nikoli doložený výrobce nebo přesné chemické složení profilu.')
    for i in range(3):
        pane = node(win, 'Glaze', id=f'window_glaze_{i+1}')
        node(pane, 'Name', f'Tabule trojskla{i+1}')
        node(pane, 'Description', 'Existence tabule podle počtu skel; tloušťka, povlak a fyzikální vlastnosti nezadané.')
    construction('construction_window_triple', 'Izolační trojsklo v plastovém rámu',
        'Obecné určení podle uživatele; podrobnosti v WindowType window_triple_plastic. Uw, Ug a g nejsou doložené. '
        'Tento odkaz navíc podporuje importéry používající constructionIdRef i pro okna.', [])

    for surface in tree.xpath('//g:Surface', namespaces=N):
        name = surface.findtext('g:Name', namespaces=N)
        kind = surface.get('surfaceType')
        if kind == 'ExteriorWall':
            surface.set('constructionIdRef', wall_id)
        elif kind == 'Roof':
            surface.set('constructionIdRef', gable_id if name.startswith('hz-central_') else flat_id)
        audit['assignments'][surface.get('id')] = surface.get('constructionIdRef')
        for op in surface.findall('g:Opening', namespaces=N):
            name = op.findtext('g:Name', namespaces=N)
            if 'garage-gate' in name:
                op.set('constructionIdRef', gate_id)
            elif name == 'central-glazed-entry':
                op.set('constructionIdRef', entry_id)
            elif name == 'central-balcony-door':
                op.set('constructionIdRef', balcony_id)
            else:
                op.set('windowTypeIdRef', 'window_triple_plastic')
            audit['assignments'][op.get('id')] = op.get('constructionIdRef') or op.get('windowTypeIdRef')
    building_desc = tree.find('.//g:Building/g:Description', namespaces=N)
    building_desc.text = ('PRACOVNÍ OBÁLKA – tři geometrické sektory, nikoli ověřené tepelné zóny. '
        'Skladby doplněné17.11.2026 podle uživatele a části statického posudku pro hasičku. '
        'Doplněná nevytápěná nepřístupná půda, předpokládaná fólie a skelná vata ve šikminách a potvrzené zateplení vrat. '
        'Půda není geometricky oddělená od ostatní prostřední části; celé prostřední Space nesmí být považováno za nevytápěné. '
        'Nedoložené vrstvy a fyzikální vlastnosti zůstávají neznámé. Rozpracované scany interiéru, HVAC a okolí nejsou zahrnuté.')
    for space in tree.xpath('//g:Space', namespaces=N):
        if space.findtext('g:Name', namespaces=N).startswith('Střední'):
            description = space.find('g:Description', namespaces=N)
            description.text += (' Pod sedlovou střechou je nevytápěná nepřístupná půda; tento Space obsahuje celý geometrický sektor '
                'bez samostatného objemu půdy. Nemá přiřazený jednotný tepelný režim.')
    current_windows = EVIDENCE/'current-exterior-windows.json'
    expected_window_pieces = 3
    if current_windows.exists():
        from scripts.vranov_gbxml_window_reconciliation import reconcile
        audit['window_reconciliation'] = reconcile(tree, current_windows)
        audit['geometry_modified'] = True
        expected_window_pieces = audit['window_reconciliation']['opening_piece_count']
        # Replace the superseded window assignment receipt with actual readback.
        existing_ids = {el.get('id') for el in tree.iter() if el.get('id')}
        audit['assignments'] = {k:v for k,v in audit['assignments'].items() if k in existing_ids}
        for op in tree.xpath('//g:Opening', namespaces=N):
            audit['assignments'][op.get('id')] = op.get('windowTypeIdRef') or op.get('constructionIdRef')
    dest = OUT / 'hasicska-zbrojnice-vranov-se-skladbami.gbxml'
    dest.write_bytes(E.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True))
    read = E.parse(str(dest), parser)
    E.XMLSchema(E.parse(str(SCHEMA), parser)).assertValid(read)
    ids = read.xpath('//@id')
    assert len(ids) == len(set(ids))
    for el in read.iter():
        for key, value in el.attrib.items():
            if key.endswith('IdRef'):
                assert value in ids, (key, value)
    assert geometry_signature(read) == before_geometry
    assert read.xpath('//g:Surface/@id', namespaces=N) == before_surface_ids
    assert len(read.xpath('//g:Opening[@windowTypeIdRef="window_triple_plastic"]', namespaces=N)) == expected_window_pieces
    assert len(read.xpath('//g:Opening[@constructionIdRef="construction_garage_gate"]', namespaces=N)) == 2
    assert len(read.xpath('//g:Glaze', namespaces=N)) == 3
    assert read.xpath('//g:Construction[@id="construction_roof_gable"]/g:LayerId/@layerIdRef', namespaces=N) == [tiles, gable_vapour, glass_wool]
    assert read.xpath('//g:Construction[@id="construction_garage_gate"]/g:LayerId/@layerIdRef', namespaces=N) == [metal, gate_insulation]
    for ident in ['material_gable_glass_wool_assumed', 'material_gable_vapour_assumed', 'material_garage_insulation_unknown']:
        assert not read.xpath('//g:Material[@id="'+ident+'"]/g:Thickness', namespaces=N)
    assert not read.xpath('//g:Space/@conditionType', namespaces=N)
    assert not read.xpath('//g:U-value|//g:Conductivity|//g:SolarHeatGainCoeff', namespaces=N)
    audit.update(schema_valid=True, id_references_valid=True, opaque_and_shell_coordinates_unchanged=True,
        window_geometry_updated='window_reconciliation' in audit,
        geometry_signature=before_geometry, xml_sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),
        surface_count=len(before_surface_ids), opening_count=len(read.xpath('//g:Opening', namespaces=N)),
        all_u_values_unresolved=True, geometric_closure_unchanged=True)
    (OUT / 'skladby-a-zdroje.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2)+'\n')
    (OUT / 'SKLADBY-CTETE-ME.txt').write_text(
        'HASIČSKÁ ZBROJNICE VRANOV – pracovní gbXML se skladbami\n\n'
        'Původní obálka3 sektorů je zachovaná; okna jsou aktualizovaná podle již uloženého sjednoceného modelu. Nejde o hotový tepelný model interiéru.\n'
        'Doplněno17.11.2026. PDF školky nebylo použito pro skladby hasičky.\n\n'
        'STĚNY: cihelné zdivo300 mm bez zateplení – uživatel; omítky a druh cihel neznámé.\n'
        'OKNA: trojskla, plastový rám – uživatel; Uw/Ug/g a další parametry neznámé.\n'
        'VRATA: plechová standardní, zateplená – uživatel; materiál a tloušťka izolace a U nezjištěné.\n'
        'VCHOD: prosklené dveře – uživatel; rám/počet tabulí a Ud neznámé.\n'
        'PLOCHÉ STŘECHY: SPIROLL200 mm + TI200 mm + kačírek80 mm + parozábrana + omítka10 mm, '
        'statický posudek11/2023 str.7–8. Pořadí v XML zvenku dovnitř; poloha parozábrany je označená interpretace. '
        'Hydroizolace ani materiál TI nejsou v posudku specifikované.\n'
        'SEDLOVÁ STŘECHA: keramické tašky, krokve80×180 mm, rozpon4,7m – str.2/9. '
        'Doplnění uživatele: nevytápěná nepřístupná půda; měla by tam být parotěsnicí fólie a pod ní skelná vata. '
        'Následně potvrzená poloha vaty ve šikminách. Fólie a vata jsou označený předpoklad s neznámou tloušťkou, nikoli zjištění posudku. '
        'Tloušťka200 mm uvedená pro ploché střechy se na šikminy nepřenáší. '
        'Půda není geometricky oddělená od ostatní prostřední části; společný Space není celá nevytápěná půda. '
        'Krokve nejsou exportované jako homogenní dřevěná vrstva180 mm.\n\n'
        'U, lambda, hustoty a kapacity nebyly vymyšlené; soubor zatím není kompletním vstupem simulace. '
        'Podlahy a vnitřní rozhraní zůstávají nepřiřazené.\n'
        'OKNA V EXPORTU: všech9 vnějších oken aktuálního modelu (dva další vnitřní prosklené díly nejsou venkovní okna). '
        'Při přechodu téměř přímého katastrálního segmentu může být jedno zdrojové okno rozdělené do více XML dílů; CADObjectId zachovává totožnost. '
        'Úplnost proti skutečné budově není potvrzená. Detail ploch a projekcí je ve skladby-a-zdroje.json.\n'
        'Ověřeno gbXML7.03 XSD, odkazy, počty přiřazení a bitově shodné souřadnice nosných ploch/objemů.\n')
    with zipfile.ZipFile(OUT / 'hasicska-zbrojnice-vranov-se-skladbami.zip', 'w', zipfile.ZIP_DEFLATED) as z:
        for file in [dest, OUT/'skladby-a-zdroje.json', OUT/'SKLADBY-CTETE-ME.txt']:
            z.write(file, file.name)
        z.write(OUT/'kontrola-exportu.json', 'puvodni-geometrie-kontrola.json')
    print(json.dumps({k: audit[k] for k in ['schema_valid','surface_count','opening_count',
        'opaque_and_shell_coordinates_unchanged','window_geometry_updated','all_u_values_unresolved']}, ensure_ascii=False))
    print(dest)


if __name__ == '__main__':
    main()
