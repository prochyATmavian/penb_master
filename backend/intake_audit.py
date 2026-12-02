"""Durable, exhaustive first-pass PENB audit over the existing source ledger.

Completion means every source page and checklist item was accounted for. It
does not certify semantic extraction, approve a model or admit a PENB method.
"""
from collections import Counter
from functools import lru_cache
from typing import Literal
from uuid import uuid4
from pydantic import Field, model_validator
from .intake_choices import OwnerField, validate_fields
from .models import Model
from . import source_data as sources, penb_input_coverage as coverage

VERSION = 'penb-intake-audit-1'
PHASES = [
    ('geometry', 'Geometrie a 3D', ['geometry', 'reference_area']),
    ('materials', 'Materiály a obálka', ['opaque', 'openings', 'bridges', 'boundaries', 'shading']),
    ('zones', 'Tepelné zóny a užívání', ['zones', 'profiles']),
    ('systems', 'Technické systémy', ['heating', 'dhw', 'ventilation', 'cooling', 'humidity', 'lighting', 'renewables']),
    ('assessment', 'Zadání a dokončení PENB', ['identity', 'purpose', 'climate', 'alternatives']),
]
LABELS = dict(documented='V podkladech', partial='Částečně', missing='Doplnit',
              estimated='Odhad k posouzení', conflict='Rozpor', not_applicable='Netýká se · doloženo',
              to_derive='Dopočítá nástroj', to_decide='Doplní zpracovatel')

class PlanMark(Model):
    code: str = Field(min_length=1, max_length=100)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    box: tuple[float, float, float, float] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def check_box(self):
        if self.box is not None:
            left, top, right, bottom = self.box
            if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
                raise ValueError('Obrys prvku musí mít platné souřadnice od 0 do 1.')
        return self


class OwnerReference(Model):
    asset_id: str
    page: int = Field(ge=1)
    label: str = Field(min_length=3, max_length=240)
    kind: Literal['plan','drawing'] | None = Field(default=None, exclude_if=lambda value: value is None)
    marks: list[PlanMark] = Field(default_factory=list, max_length=60, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def marked_plan(self):
        if self.kind == 'plan' and not self.marks:
            raise ValueError('Půdorys u otázky musí mít vyznačené prvky.')
        return self


class Finding(Model):
    part: str = Field(min_length=3, max_length=500)
    status: Literal['documented', 'partial', 'missing', 'estimated', 'conflict', 'not_applicable', 'to_derive', 'to_decide']
    fact_ids: list[str] = Field(default_factory=list, max_length=2000)
    missing: list[str] = Field(default_factory=list, max_length=100)
    next_action: str = Field(default='', max_length=2000)
    route: Literal['documents', 'site', 'owner', 'model', 'specialist'] = 'documents'
    owner_instruction: str | None = Field(
        default=None, min_length=20, max_length=1200, exclude_if=lambda value: value is None,
        description='Jedna srozumitelná věta pro formulář: co přesně chybí, kde nebo jak to zadavatel ověří a proč je to potřeba pro PENB.',
    )
    owner_references: list[OwnerReference] = Field(default_factory=list, max_length=6,
        exclude_if=lambda value:not value,
        description='Ověřené strany podkladů pro zadavatele, s běžným názvem prvku a popisem polohy ve výkrese.')
    owner_plan_elements: list[str] = Field(default_factory=list, max_length=60, exclude_if=lambda value: not value,
        description='Značky konkrétních prvků dotazu, každá musí být vyznačená v půdorysu v owner_references.')
    owner_fields: list[OwnerField] = Field(default_factory=list,max_length=60,exclude_if=lambda value:not value,
        description='Pole pro chybějící či rozporné údaje. Doloženou volbu potřebnou k odvození dalších vstupů lze připojit s documented_choice a odkazy na fakta. Takové pole se zadavateli nezobrazí.')

    @model_validator(mode='after')
    def actionable(self):
        if self.status not in ('documented', 'not_applicable') and (not self.missing or len(self.next_action.strip()) < 10):
            raise ValueError('Neúplný bod musí vyjmenovat chybějící údaje a konkrétní další krok.')
        if len(set(self.fact_ids)) != len(self.fact_ids):
            raise ValueError('Duplicitní odkazy na zdrojové údaje.')
        marked = {mark.code for ref in self.owner_references if ref.kind == 'plan' for mark in ref.marks}
        if set(self.owner_plan_elements) - marked:
            raise ValueError('Každý prvek otázky musí být vyznačený v příslušném půdorysu.')
        if any(field.dataset=='plan_elements' for field in self.owner_fields) and not self.owner_plan_elements:
            raise ValueError('Výběr v půdorysu vyžaduje vyznačené prvky otázky.')
        validate_fields(self.owner_fields)
        if any(set(field.documented_choice.fact_ids)-set(self.fact_ids) for field in self.owner_fields if field.documented_choice):
            raise ValueError('Doložená volba musí odkazovat na fakta tohoto zjištění.')
        return self


class Review(Model):
    requirement_id: str
    scope_note: str = Field(min_length=20, max_length=3000,
        description='Jak byl prověřen celý rozsah budovy, všechny odlišné typy/provozy a všechny dodané podklady. Jedna známá stěna nepokrývá zbytek budovy.')
    findings: list[Finding] = Field(min_length=1, max_length=1000)


class SavedReview(Review):
    source_manifest_sha256: str
    facts_sha256: str
    original_manifest_sha256: str | None = None


class Receipt(Model):
    id: str
    created: str
    audit_sha256: str
    source_manifest_sha256: str
    requirements_sha256: str


class Stored(Model):
    reviews: dict[str, SavedReview] = Field(default_factory=dict)
    receipts: list[Receipt] = Field(default_factory=list, max_length=2000)


class Record(Model):
    revision: int
    source_manifest_sha256: str
    reviews: list[Review] = Field(min_length=1, max_length=100)


class Finish(Model):
    revision: int
    audit_sha256: str


def ledger(doc):
    return Stored.model_validate((doc.intake_flow or {}).get('audit') or {})


def linked_facts(doc, requirement_id):
    # Assignment/consumption can change later without erasing the source audit.
    return [{k: v for k, v in f.items() if k not in ('targets', 'element_ids')}
            for f in (doc.source_data or {}).get('facts', [])
            if not f.get('actual_state') and any(r['requirement_id'] == requirement_id for r in f.get('requirement_links', []))]


def manifest(doc, inventory, exclude=()):
    # Include non-page native models too; uploading one reopens scope review.
    assets = [dict(id=e['id'], filename=e['filename'], sha256=e.get('sha256'), kind=e.get('kind'))
              for e in doc.evidence if e['id'] not in exclude and not e.get('generated') and not e.get('actual_state_photo') and not
              (e.get('kind') == 'penb_artifact' and e.get('penb_role') in ('protocol', 'native_input', 'result'))]
    context = (doc.source_data or {}).get('model_context')
    return sources.digest(dict(assets=sorted(assets, key=lambda e: e['id']),
        pages=[(p['asset_id'], p['page'], p['sha256']) for p in inventory if p['asset_id'] not in exclude], context=context))


def answer_requirements(entries):
    related=set()
    for entry in entries:
        question=entry['question']
        if question.get('requirement_id') in coverage.INDEX:
            related.add(question['requirement_id'])
        if question.get('type')=='presence':
            related.update(row['id'] for row in coverage.CATALOG
                           if row['condition']==question.get('condition') or row['group']==question.get('group'))
    return related


def review_manifests(doc,inventory):
    full=manifest(doc,inventory)
    owner={asset['id']:asset for asset in doc.evidence if asset.get('owner_questionnaire')}
    if not owner:
        return full,full,{},{}
    questionnaire=(doc.intake_flow or {}).get('questionnaire') or {}
    legacy={}
    for entry in [*questionnaire.get('history',[]),*questionnaire.get('answers',{}).values()]:
        if entry.get('asset_id') in owner:
            legacy.setdefault(entry['asset_id'],[]).append(entry)
    original=manifest(doc,inventory,owner)
    affected={}
    for asset_id,asset in owner.items():
        requirements=asset.get('owner_requirement_ids') or answer_requirements(legacy.get(asset_id,[])) or coverage.INDEX
        for requirement in requirements:
            affected.setdefault(requirement,[]).append((asset_id,asset.get('sha256')))
    scoped={key:sources.digest([original,sorted(values)]) for key,values in affected.items()}
    return full,original,scoped,owner


def preserve_review_scopes(before,after):
    full,original,scoped,owner=review_manifests(before,sources.inventory(before,include_native=True))
    if not owner:
        return
    audit=(after.intake_flow or {}).get('audit') or {}
    for key,review in audit.get('reviews',{}).items():
        if review['source_manifest_sha256']==full:
            review.update(source_manifest_sha256=scoped.get(key,original),original_manifest_sha256=original)


def validate_review(doc, review):
    if review.requirement_id not in coverage.INDEX:
        raise ValueError('Neznámý požadavek PENB: ' + review.requirement_id)
    spec = coverage.INDEX[review.requirement_id]
    facts = {f['id']: f for f in linked_facts(doc, review.requirement_id)}
    referenced = {id for item in review.findings for id in item.fact_ids}
    if referenced != set(facts):
        raise ValueError('Posouzení musí zahrnout všechny uložené související údaje; chybí nebo přebývá: ' +
                         ', '.join(sorted(referenced ^ set(facts))))
    mode = sources.model_state(doc)
    assets = sources.assets(doc)
    for item in review.findings:
        for ref in item.owner_references:
            asset=assets.get(ref.asset_id)
            if not asset or ref.page>(asset.get('pages') or 1):
                raise ValueError('Odkaz v otázce musí vést na existující stranu podkladu.')
        values = [facts[id] for id in item.fact_ids if facts[id].get('disposition') != 'exclude']
        primary = [f for f in values if any(l['requirement_id'] == spec['id'] and l['role'] == 'value' for l in f.get('requirement_links', []))]
        stale = any(any(aid not in assets or assets[aid].get('sha256') != sha for aid, sha in f.get('source_hashes', {}).items()) for f in values)
        if item.status == 'documented' and any(f['status']=='conflict' for f in values):
            raise ValueError('Rozporné zdrojové údaje musí zůstat viditelné jako rozpor nebo částečné pokrytí.')
        if item.status == 'documented' and (not primary or stale or any(f['status'] != 'documented' or f['state'] != mode for f in primary)):
            raise ValueError('V podkladech vyžaduje aktuální doloženou hodnotu pro celý uvedený rozsah, nikoli pouze kontext.')
        if item.status == 'missing' and any(f['status'] == 'documented' and f['state'] == mode for f in primary):
            raise ValueError('Doložený údaj nelze ztratit mezi chybějícími; použijte částečné pokrytí a vypište zbývající hodnoty.')
        if item.status == 'not_applicable' and (not spec['condition'] or stale or not any(
                f['status'] == 'documented' and f['state'] == mode and f['value'] is False and
                any(l['requirement_id'] == spec['id'] and l['role'] == 'not_applicable' for l in f.get('requirement_links', [])) for f in values)):
            raise ValueError('Netýká se vyžaduje aktuální zdroj výslovné nepřítomnosti; neznámé není nepřítomné.')
        if item.status == 'not_applicable' and any(f['state']==mode and f['status'] in ('documented','estimated','conflict')
                and f.get('value') is not None and f['value'] is not False for f in primary):
            raise ValueError('Doložená nepřítomnost odporuje uloženým parametrům; zachovejte rozpor a oba zdroje.')
        if item.status == 'to_derive' and spec['stage'] != 'model':
            raise ValueError('Dopočet modelu nelze použít místo chybějícího podkladu budovy.')
        if item.status == 'to_decide' and spec['stage'] != 'specialist' and spec['route'] != 'specialist':
            raise ValueError('Odborná volba nenahrazuje zjištění skutečného provedení budovy.')


def state(doc, requirement_id=None, page_offset=0, page_limit=30):
    inventory = sources.inventory(doc,include_native=True)
    stored = ledger(doc)
    source_sha,original_sha,scoped,owner = review_manifests(doc,inventory)
    requirements_sha = sources.digest(coverage.CATALOG)
    saved_pages = {(p['asset_id'], p['page']): p for p in (doc.source_data or {}).get('pages', [])}
    pages = []
    for p in inventory:
        review = saved_pages.get((p['asset_id'], p['page']))
        current = bool(review and review['sha256'] == p['sha256'])
        pages.append(dict(asset_id=p['asset_id'], page=p['page'], filename=p['filename'],
            visual_required=p['visual_required'], read_error=p['read_error'],
            status=review['status'] if current else 'unreviewed',
            note=review['note'] if current else '', fact_ids=review['fact_ids'] if current else []))
    rows = []
    original_reviewed=set()
    for spec in coverage.CATALOG:
        review = stored.reviews.get(spec['id'])
        facts = linked_facts(doc, spec['id'])
        current = bool(review and review.source_manifest_sha256 in (source_sha,scoped.get(spec['id'],original_sha))
                       and review.facts_sha256 == sources.digest(facts))
        if current:
            try:
                validate_review(doc, review)
            except ValueError:
                current = False
        if current or review and (review.source_manifest_sha256==original_sha or review.original_manifest_sha256==original_sha):
            original_reviewed.add(spec['id'])
        rows.append(dict(**spec, reviewed=current, stale=bool(review and not current),
            scope_note=review.scope_note if review else '',
            findings=[f.model_dump(mode='json') for f in review.findings] if review else [],
            fact_ids=[f['id'] for f in facts]))
    unclassified = [f['id'] for f in (doc.source_data or {}).get('facts', [])
                    if not f.get('actual_state') and not f.get('requirement_links') and f.get('disposition') != 'exclude']
    blockers = []
    if not inventory:
        blockers.append('Nejsou dodané čitelné dokumenty nebo fotografie pro úplný první průchod.')
    pending_pages = [p for p in pages if p['status'] in ('unreviewed', 'deferred') or p['read_error']]
    if pending_pages:
        blockers.append(f'Prověřit zbývající nebo nečitelné listy: {len(pending_pages)}.')
    pending_rows = [r for r in rows if not r['reviewed']]
    if pending_rows:
        blockers.append(f'Uzavřít posouzení všech oblastí PENB: zbývá {len(pending_rows)} bodů.')
    if unclassified:
        blockers.append(f'Přiřadit uložené údaje k požadavkům PENB nebo zdůvodnit jejich vyloučení: {len(unclassified)}.')
    audit_sha = sources.digest(dict(version=VERSION, source_manifest=source_sha, requirements=requirements_sha,
        pages=pages, rows=rows, unclassified=unclassified))
    receipt = next((r for r in reversed(stored.receipts) if r.audit_sha256 == audit_sha), None)
    complete = bool(receipt and not blockers)
    remaining = [dict(requirement_id=r['id'], label=r['label'], **item)
                 for r in rows if r['reviewed'] for item in r['findings'] if item['status'] not in ('documented', 'not_applicable')]
    if requirement_id is not None and requirement_id not in coverage.INDEX:
        raise ValueError('Neznámý požadavek PENB.')
    selected = [r for r in rows if requirement_id is None or r['id'] == requirement_id]
    facts = (doc.source_data or {}).get('facts', [])
    if requirement_id:
        facts = [f for f in facts if f['id'] in set(selected[0]['fact_ids'])]
    if requirement_id:
        remaining=[r for r in remaining if r['requirement_id']==requirement_id]
    original_pages=[p for p in pages if p['asset_id'] not in owner]
    answer_pages=[p for p in pages if p['asset_id'] in owner]
    pending_set={(p['asset_id'],p['page']) for p in pending_pages}
    def reviewed_pages(items):
        return sum((p['asset_id'],p['page']) not in pending_set for p in items)
    return dict(version=VERSION, project_id=doc.id, revision=doc.revision,
        status='complete' if complete else 'stale' if stored.receipts else 'in_progress' if stored.reviews or saved_pages else 'not_started',
        complete=complete, can_finish=not blockers, blockers=blockers,
        audit_sha256=audit_sha, source_manifest_sha256=source_sha, requirements_sha256=requirements_sha,
        rows=selected, remaining=remaining, unclassified_fact_ids=unclassified,
        counts=dict(pages=len(pages), reviewed_pages=len(pages)-len(pending_pages), requirements=len(rows),
                    reviewed_requirements=len(rows)-len(pending_rows), findings=sum(len(r['findings']) for r in rows),
                    remaining=len(remaining), **dict(Counter(i['status'] for r in rows if r['reviewed'] for i in r['findings']))),
        original_counts=dict(pages=len(original_pages),reviewed_pages=reviewed_pages(original_pages),
                             requirements=len(rows),reviewed_requirements=len(original_reviewed)),
        answer_counts=dict(pages=len(answer_pages),reviewed_pages=reviewed_pages(answer_pages),
                           requirements=len(scoped),reviewed_requirements=sum(r['reviewed'] for r in rows if r['id'] in scoped)),
        inventory=[] if requirement_id else pages[page_offset:page_offset+page_limit], page_offset=page_offset,
        next_page_offset=page_offset+page_limit if page_offset+page_limit < len(pages) else None,
        facts=facts if requirement_id else [], phases=[dict(id=id, label=label, groups=groups) for id, label, groups in PHASES],
        receipt=receipt.model_dump(mode='json') if receipt else None,
        schemas=dict(record=Record.model_json_schema(), finish=Finish.model_json_schema()),
        semantic_extraction_certified=False, can_generate_valid_penb=False)


def summary(report):
    """Mutation responses must not replay the growing ledger into agent context."""
    keys=('version','project_id','revision','status','complete','can_finish','blockers','audit_sha256',
          'source_manifest_sha256','requirements_sha256','counts','original_counts','answer_counts','receipt','semantic_extraction_certified','can_generate_valid_penb')
    return {**{k:report[k] for k in keys},'next_requirement_ids':[r['id'] for r in report['rows'] if not r['reviewed']]}


@lru_cache(maxsize=1)
def calculation_schema():
    from .penb_assessment_models import Assessment
    return Assessment.model_json_schema()


def contract(group=None, field=None, definition=None):
    """Navigate the real method contract one branch at a time, without a schema dump."""
    from .penb_workflow import GROUP_FIELDS
    if group is None:
        if field or definition:raise ValueError('Nejprve vyberte oblast zadání.')
        return dict(groups=[dict(id=id,fields=fields) for id,fields in GROUP_FIELDS.items()],
            next_step='Vyberte jen oblast skutečně přítomné soustavy; field a definition načítají konkrétní část živého schématu.')
    if group not in GROUP_FIELDS:raise ValueError('Neznámá oblast PENB.')
    schema=calculation_schema();properties=schema['properties']
    if field is not None and field not in GROUP_FIELDS[group]:raise ValueError('Pole nepatří vybrané oblasti zadání.')
    if definition and not field:raise ValueError('Definice musí patřit konkrétnímu výpočtovému poli.')
    selected=properties.get(field) if field else None
    def refs(value):
        found=set()
        if isinstance(value,dict):
            if '$ref' in value:found.add(value['$ref'].rsplit('/',1)[-1])
            for item in value.values():found.update(refs(item))
        elif isinstance(value,list):
            for item in value:found.update(refs(item))
        return found
    if definition:
        reachable=refs(selected);pending=list(reachable)
        while pending:
            for name in refs(schema.get('$defs',{}).get(pending.pop(),{})):
                if name not in reachable:reachable.add(name);pending.append(name)
        if definition not in reachable:raise ValueError('Definice nepatří zvolené výpočtové větvi.')
        selected=schema['$defs'][definition]
    fields=[dict(id=id,required=id in schema.get('required',[]),
                 title=properties.get(id,{}).get('title',id),description=properties.get(id,{}).get('description','')[:350],
                 definitions=sorted(refs(properties.get(id,{})))) for id in GROUP_FIELDS[group]]
    return dict(group=group,field=field,definition=definition,fields=fields,
        schema=selected,dependent_definitions=sorted(refs(selected)),
        requirements=[r for r in coverage.CATALOG if r['group']==group],
        note='Přesný výřez živého schématu. Volitelná větev není automaticky povinná; doložte výběr metody a všechny její potřebné vstupy.')


def record(doc, body):
    if body.revision != doc.revision:
        raise ValueError('Konflikt revizí: obnovte registr podkladů.')
    full,original,scoped,_=review_manifests(doc,sources.inventory(doc,include_native=True))
    if body.source_manifest_sha256 != full:
        raise ValueError('Sada podkladů se změnila; načtěte aktuální první průchod.')
    if len({r.requirement_id for r in body.reviews}) != len(body.reviews):
        raise ValueError('Duplicitní posouzení požadavku.')
    saved = ledger(doc)
    for review in body.reviews:
        validate_review(doc, review)
        saved.reviews[review.requirement_id] = SavedReview(**review.model_dump(),
            source_manifest_sha256=scoped.get(review.requirement_id,original),original_manifest_sha256=original,
            facts_sha256=sources.digest(linked_facts(doc, review.requirement_id)))
    out = doc.model_copy(deep=True)
    out.intake_flow = {**(doc.intake_flow or {}), 'audit': saved.model_dump(mode='json')}
    return out


def finish(doc, body):
    from . import store
    if body.revision != doc.revision:
        raise ValueError('Konflikt revizí: obnovte registr podkladů.')
    report = state(doc)
    if body.audit_sha256 != report['audit_sha256']:
        raise ValueError('První průchod se změnil; zkontrolujte aktuální přehled.')
    if not report['can_finish']:
        raise ValueError('První průchod není úplný: ' + ' '.join(report['blockers']))
    saved = ledger(doc)
    saved.receipts.append(Receipt(id=uuid4().hex, created=store.now(), audit_sha256=report['audit_sha256'],
        source_manifest_sha256=report['source_manifest_sha256'], requirements_sha256=report['requirements_sha256']))
    out = doc.model_copy(deep=True)
    out.intake_flow = {**(doc.intake_flow or {}), 'audit': saved.model_dump(mode='json')}
    return out
