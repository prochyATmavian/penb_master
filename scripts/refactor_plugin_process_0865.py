"""One-time, hash-guarded move of 0.8.64 guidance into routed references.

The frozen input and section receipt make preservation auditable. Not a release
command: later contributions edit the references directly, never rerun this.
"""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'artifacts/plugin-process-optimization-2026-10-25'
PLUGIN = ROOT / 'integrations/plugins/rebuild-assistant'
SOURCE = ROOT / 'integrations/skills/rebuild-local'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def category(skill, line):
    if line < 111:
        return 'operational' if line in (38, 69) else 'ground'
    if skill == 'rebuild-local':
        if line < 147: return 'source-transfer'
        if line < 182: return 'source-transfer'
        if line < 203: return 'openings'
        if line < 286: return 'source-transfer'
        if line < 354: return 'openings'
        if line < 413: return 'source-transfer'
        if line < 466: return 'document-quality'
        if line < 972: return 'penb'
        if line < 1004: return 'evidence'
        if line < 1075: return 'consumption'
        if line < 1204: return 'operational'
        if line < 1352: return 'penb'
        return 'scans-and-repair'
    if line < 147: return 'source-transfer'
    if line < 182: return 'source-transfer'
    if line < 203: return 'openings'
    if line < 207: return 'evidence'
    if line < 286: return 'source-transfer'
    if line < 358: return 'openings'
    if line < 417: return 'source-transfer'
    if line < 432: return 'document-quality'
    if line < 477: return 'penb'
    if line == 522: return 'document-quality'
    if line < 585: return 'evidence'
    if line == 592: return 'consumption'
    if line < 726: return 'operational'
    return 'scans-and-repair'


ROUTES = '''| Situace / krok | Přečti před provedením |
| --- | --- |
| Příjem, zdroje, fotografie, okolí, evidence a předání | [evidence](references/manuals/evidence.md), [veřejné podklady](../reconstruct-building/references/public-sources-workflow.md), [vnější podmínky](../reconstruct-building/references/environment-workflow.md) podle právě řešeného tématu |
| Dokumentový model: kalibrace, patra, přepis, přejímka | [výkresy](../reconstruct-building/references/drawing-workflow.md), [audit dispozice](../reconstruct-building/references/drawing-audit-workflow.md), [fyzická přejímka](references/manuals/document-quality.md) |
| Stav modelu, skladby, U, zdrojové objemy, přenos údajů | [přenos a stav](references/manuals/source-transfer.md); povinně před přiřazením katalogu / přípravou výpočtu |
| Otvory, hostitelé, světlíky, schodišťová rozhraní | [otvory a rozhraní](references/manuals/openings.md); související vzduchové objemy také přenos a stav |
| RoomPlan, IFC, GLB, registrace, prostorové opravy | [scany](../reconstruct-building/references/scan-workflow.md), [návaznosti a opravy](references/manuals/scans-and-repair.md) |
| Provozní EnergyPlus: zóny, export, všechny varianty, roční běh | [provozní postup](references/manuals/operational.md), [zemina](references/manuals/ground.md); před solverem také přenos a stav a přezkum prostředí |
| PENB, reference, porovnání s DEKSOFT / Energie, pracovní protokol | [normová větev](../reconstruct-building/references/penb-workflow.md), [metody a omezení](references/manuals/penb.md); aktuální stav ověř v API |
| Faktury, měření, Home Assistant / Loxone, odhalování spotřeby | [spotřeba a cílené testy](references/manuals/consumption.md) |
'''


def main():
    expected = json.loads((REPORT/'baseline-source-hashes.json').read_text())
    # Reject overlapping work instead of overwriting a concurrent contribution.
    for rel, digest in expected.items():
        current = PLUGIN/rel
        if sha(current.read_bytes()) != digest:
            raise RuntimeError(f'Concurrent plugin edit: {rel}; merge first')
    original_source = (REPORT/'baseline-standalone/SKILL.md').read_bytes()
    if (SOURCE/'SKILL.md').read_bytes() != original_source:
        raise RuntimeError('Concurrent standalone skill edit; merge first')
    modules = {}
    receipt = []
    for name, data in [('rebuild-local', original_source), ('reconstruct-building',
            (REPORT/'baseline/skills/reconstruct-building/SKILL.md').read_bytes())]:
        text = data.decode()
        front_end = text.index('---', 3)+3
        body = text[front_end:]
        starts = [m.start() for m in re.finditer(r'^#{1,3} ', body, re.M)]
        assert not body[:starts[0]].strip()
        for i, start in enumerate(starts):
            section = body[start:starts[i+1] if i+1 < len(starts) else len(body)]
            line = text[:front_end+start].count('\n')+1
            group = category(name, line)
            # Links previously resolved from reconstruct-building/SKILL.md.
            normalized = re.sub(r'\]\(references/([^)]*)\)',
                r'](../../../reconstruct-building/references/\1)', section)
            digest = sha(normalized.encode())
            entries = modules.setdefault(group, {})
            if digest not in entries:
                entries[digest] = normalized
            receipt.append(dict(skill=name, line=line, title=section.splitlines()[0],
                original_sha256=sha(section.encode()), relocated_sha256=digest,
                target=f'references/manuals/{group}.md', content=normalized))
    for group, entries in modules.items():
        path = SOURCE/f'references/manuals/{group}.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'# Technický postup: {group}\n\n'
            'Přečti při odpovídající situaci z rozcestníku SKILL.md. Text zachovává\n'
            'technická pravidla výchozí verze 0.8.64, totožné oddíly jsou sloučené.\n'
            'Dílčí příklady nejsou výchozí hodnoty pro novou budovu. Při změně API\n'
            'ověř aktuální schéma a stav. Novější konkrétní pravidlo nahrazuje starší\n'
            'postup ve stejném rozsahu; ostatní omezení zůstávají platná.\n\n'
            + '\n'.join(entries.values()))
    for name, path in [('rebuild-local', SOURCE/'SKILL.md'),
            ('reconstruct-building', PLUGIN/'skills/reconstruct-building/SKILL.md')]:
        old = path.read_text()
        front = old[:old.index('---', 3)+3]
        intro = ('Ovládej a ověřuj existující model, provozní výpočet nebo měření.'
            if name == 'rebuild-local' else
            'Sestav a ověř pracovní model z doložených podkladů nebo připrav zadání PENB.')
        routes = ROUTES if name == 'rebuild-local' else ROUTES.replace(
            '(references/manuals/', '(../rebuild-local/references/manuals/').replace(
            '(../reconstruct-building/references/', '(references/')
        common = 'references/' if name == 'rebuild-local' else '../rebuild-local/references/'
        path.write_text(front + f'\n\n# RE:BUILD: {name}\n\n{intro}\n\n'
            f'**Nejprve přečti [společný proces]({common}process-core.md).** Urči cíl,\n'
            'rozsah a stav projektu. Postupuj jeho šesti kroky v rozsahu zadání;\n'
            'při pokračování načti aktuální plán a navazuj na doložený stav.\n'
            'Jasné zadání proveď, nezůstávej u návrhu postupu.\n\n'
            '## Technické návody podle aktuálního kroku\n\n' + routes + '\n'
            'Přečti vybraný návod před prvním zásahem nebo závěrem v dané větvi.\n'
            'Návody pro jinou větev načítej až při její potřebě. Neznámý nástroj\n'
            'nejprve ověř přes get_rebuild_operations a skutečné schéma; nevymýšlej\n'
            'parametry. Chybějící připojení není úspěšně provedená kontrola.\n\n'
            '## Podmínka dokončení\n\n'
            'Předej skutečně uložené a zkontrolované výstupy v požadovaném rozsahu,\n'
            'jejich zdroje a konkrétní omezení. Úspěch solveru ani replay sám\n'
            'nepotvrzuje věrnost budovy nebo úplnou normovou shodu PENB.\n'
            'Výsledek pouze z dostupné části budovy označ jako částečný.\n\n'
            f'Při úpravě pluginu použij [pravidla příspěvků]({common}contributing-process.md).\n')
    (REPORT/'relocation.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(dict(sections=len(receipt), modules=len(modules),
        unique_sections=sum(map(len, modules.values())))))


if __name__ == '__main__':
    main()
