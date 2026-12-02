"""Conditional owner questionnaire derived from the completed source audit.

Answers are source statements, never human reviews or accepted calculation
inputs. A batch creates one immutable source; the existing exhaustive audit
must account for it before the PENB workflow can continue.
"""
import copy, hashlib, json
from typing import Literal
from uuid import uuid4
from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr
from .models import Model
from . import intake_audit, intake_choices as picker, intake_question_guidance as guidance, source_data, store
from . import intake_annotations as annotations
from . import intake_equipment as equipment

GATES = {
 'mechanical': ('mechanical_ventilation_present', 'Je v budově nucené větrání nebo vzduchotechnika?', 'ventilation'),
 'cooling': ('cooling_present', 'Je v budově chlazení nebo klimatizace?', 'cooling'),
 'humidity': ('humidity_control_present', 'Je v budově aktivní zvlhčování nebo odvlhčování?', 'humidity'),
 'pv': ('pv_present', 'Je k budově připojena fotovoltaika?', 'renewables'),
 'solar': ('solar_thermal_present', 'Je v budově solární ohřev vody?', 'renewables'),
 'heating': ('heating_present', 'Je některá část budovy vytápěná?', 'heating'),
 'dhw': ('dhw_present', 'Připravuje se pro budovu teplá voda?', 'dhw'),
}
PRESENCE_ROWS = {'cooling.presence': 'cooling', 'humidity.presence': 'humidity'}
SOURCE_CONDITIONS = {'heating.sources':'heating', 'dhw.coverage':'dhw', **PRESENCE_ROWS}
FOLLOWUP_LABELS = {'cooling.presence':'Které prostory se chladí a kdy?',
 'humidity.presence':'Kde se upravuje vlhkost a jak?',
 'heating.sources':'Čím se vytápí jednotlivé části budovy?',
 'dhw.coverage':'Jak a kde se připravuje teplá voda?'}
PURPOSE_INSTRUCTION = 'Podle zadání vyberte, k čemu průkaz potřebujete, aby se použily odpovídající požadavky PENB.'
PURPOSE_AND_STATE_INSTRUCTION = 'Podle zadání vyberte, k čemu průkaz potřebujete a jaký stav budovy se posuzuje, aby se použily odpovídající požadavky PENB.'

class SelectedDocument(Model):
    asset_id: str
    page: int = Field(ge=1,strict=True)

class DocumentSelection(Model):
    document: SelectedDocument

class PickerSelection(Model):
    selections: dict[str, StrictStr | StrictInt | StrictFloat | list[StrictStr] | annotations.Selection | equipment.Selection] = Field(min_length=1,max_length=60)
    documents: dict[str,SelectedDocument] = Field(default_factory=dict,max_length=60,
        exclude_if=lambda value:not value)

class EstimateSelection(Model):
    use_estimate: Literal[True]
    known_answer: PickerSelection | DocumentSelection | None = Field(default=None,exclude_if=lambda value:value is None)

class MapSelection(Model):
    use_map_location: Literal[True]
    location_sha256: str = Field(min_length=64,max_length=64)

class Answer(Model):
    question_id: str
    value: StrictBool | EstimateSelection | DocumentSelection | PickerSelection | MapSelection | None

class Record(Model):
    revision: int
    questionnaire_sha256: str
    answers: list[Answer] = Field(min_length=1, max_length=1000)

def ledger(doc):
    return copy.deepcopy((doc.intake_flow or {}).get('questionnaire') or {})

def map_identity(doc):
    location=copy.deepcopy((doc.intake_flow or {}).get('location'))
    if not location or not all(type(location.get(key)) in (int,float) for key in ('latitude','longitude')):return None
    if not 48<=location['latitude']<=52 or not 12<=location['longitude']<=19:return None
    return {**location,'location_sha256':source_data.digest(location),'basis':'user_map_selection','legal_identifiers_verified':False}

def pending_entries(doc):
    return [entry for entry in ((doc.intake_flow or {}).get('questionnaire') or {}).get('answers',{}).values()
            if entry.get('pending')]

def answer_work(doc,report):
    pending=pending_entries(doc)
    original,answers=report['original_counts'],report['answer_counts']
    original_complete=original['pages']>0 and original['pages']==original['reviewed_pages'] and original['requirements']==original['reviewed_requirements']
    followup=original_complete and not report['complete'] and answers['pages']>0
    outstanding={row['id'] for row in report['rows'] if not row['reviewed']} if followup else set()
    affected=intake_audit.answer_requirements(pending)|outstanding
    return dict(pending=len(pending),ready=bool(pending or followup),supplement=original_complete and bool(pending or followup),
                count=len(pending) or (len(((doc.intake_flow or {}).get('questionnaire') or {}).get('answers',{})) if followup else 0),
                requirements=len(affected))

def external_signature(doc):
    """Owner batches can extend the form; any other source change reopens it."""
    own = set(ledger(doc).get('asset_ids', []))
    assets = sorted((e['id'], e.get('sha256')) for e in doc.evidence if not e.get('generated') and not e.get('actual_state_photo') and e['id'] not in own)
    facts = [{k:v for k,v in f.items() if k not in ('targets', 'element_ids')}
             for f in (doc.source_data or {}).get('facts', [])
             if not f.get('actual_state') and not any(s['asset_id'] in own for s in f.get('source_refs', []))]
    return source_data.digest(dict(assets=assets, facts=facts, context=(doc.source_data or {}).get('model_context')))

def questionnaire_source_state(doc):
    context=(doc.source_data or {}).get('model_context')
    if context:
        return source_data.model_state(doc)
    states={f['state'] for f in documented_facts(doc).values()}
    return next(iter(states)) if len(states)==1 else source_data.model_state(doc)


def documented_facts(doc):
    own = set(ledger(doc).get('asset_ids', []))
    assets = {e['id']:e.get('sha256') for e in doc.evidence}
    result={}
    for fact in (doc.source_data or {}).get('facts', []):
        if fact.get('actual_state') or fact['status']!='documented' or fact.get('disposition')=='exclude' or fact.get('value') is None:
            continue
        refs=fact.get('source_refs',[])
        if not refs or any(ref['asset_id'] in own or ref['asset_id'] not in assets for ref in refs):
            continue
        if any(assets.get(key)!=sha for key,sha in fact.get('source_hashes',{}).items()):
            continue
        result[fact['id']]=fact
    return result


def presence(doc):
    result = {}
    from .intake_technologies import reported_presence
    reported=reported_presence(doc)
    state=questionnaire_source_state(doc)
    facts=[fact for fact in documented_facts(doc).values() if fact['state']==state]
    for condition, (prop, _, _) in GATES.items():
        values = []
        for f in facts:
            explicit = f.get('property') == prop and isinstance(f.get('value'), bool)
            absent = f.get('value') is False and any(l['role']=='not_applicable' and intake_audit.coverage.INDEX[l['requirement_id']]['condition']==condition for l in f.get('requirement_links', []))
            # One positive example proves existence; absence must cover the whole building.
            if (explicit or absent) and (f['value'] is True or f.get('scope') == 'whole_building'):
                values.append(f['value'])
        result[condition] = dict(value=values[0] if values and len(set(values))==1 else True if True in values else None,
                                 conflict=len(set(values))>1, documented=bool(values))
        response=reported.get(condition)
        if response and response['presence'] in ('yes','no'):
            value=response['presence']=='yes'
            if values and any(v!=value for v in values):
                result[condition].update(value=True if value or True in values else False,conflict=True,documented=False,reported_value=value)
    return result

def questions(report, include_processing=False):
    result=[]
    for row in report['rows']:
        if not row['reviewed'] or row.get('stale') or row['stage']!='building': continue
        for finding in row['findings']:
            if finding['status'] in ('documented', 'not_applicable', 'to_derive', 'to_decide'): continue
            if finding['route'] in ('specialist','model') and not (include_processing and
                any(field.get('documented_choice') for field in finding.get('owner_fields',[]))):
                continue
            key=source_data.digest([row['id'], finding['part'], finding['missing']])[:24]
            question=dict(id=key, type='text', label=FOLLOWUP_LABELS.get(row['id'],row['label']),
                missing=finding['missing'],requirement_id=row['id'],group=row['group'],part=finding['part'],
                condition=SOURCE_CONDITIONS.get(row['id'],row['condition']),route=finding['route'],
                help=finding['next_action'],status=finding['status'])
            if finding.get('owner_instruction'):
                question['instruction']=finding['owner_instruction']
            if finding.get('owner_references'):
                question['references']=finding['owner_references']
            if finding.get('owner_fields'):
                question['owner_fields']=finding['owner_fields']
            result.append(question)
    return result

def question_data(question):
    return {key:value for key,value in question.items() if key not in ('instruction','references','estimate_allowed','hidden','requested_values','picker_fields','documented_choices','prepared_regions','map_identity')}

def estimate_allowed(question):
    return question.get('group') not in ('identity','purpose')

def plan_choices(references):
    return {
        f"{ref['selection_key']}:{index}": {
            **mark, 'asset_id':ref['asset_id'], 'filename':ref['filename'],
            'page':ref['page'], 'plan':ref['label'],
        }
        for ref in references if ref.get('selection_key')
        for index, mark in enumerate(ref.get('marks',[]))
    }

def purpose_fields(fields):
    if not fields:
        fields=[
            dict(id='purpose',label='K čemu PENB potřebujete?',dataset='purpose'),
            dict(id='state',label='Hodnocený stav budovy',dataset='building_state'),
        ]
    if not any(field['id']=='purpose' and field['dataset']=='purpose' for field in fields):
        return fields
    existing={field['id']:field for field in fields}
    return [
        *[field for field in fields if field['id'] not in ('decision_event','decision_date')],
        {**existing.get('decision_event',{}), 'id':'decision_event',
         'label':'Stav povolení nebo zahájení změny','dataset':'decision_event',
         'when':['purpose',['permit','completion','renovation']]},
        {**existing.get('decision_date',{}), 'id':'decision_date',
         'label':'Datum rozhodné pro požadavky PENB','dataset':'decision_date',
         'when':['decision_event',['permit_became_final','works_started_without_permit']]},
    ]

def form_fields(doc, qs, prepared):
    facts= {key:fact for key,fact in documented_facts(doc).items() if fact['state']==questionnaire_source_state(doc)}
    evidence={asset['id']:asset for asset in doc.evidence}
    open_fields, locked = {}, {}
    for q in qs:
        raw=prepared.get('fields',{}).get(q['id'],q.get('owner_fields',[]))
        if q['requirement_id']=='purpose.assessment':
            raw=purpose_fields(raw)
        parts=picker.form_fields(annotations.fields(q,raw))
        choices, remaining, inapplicable = {}, [], set()
        for field in parts:
            when=field.get('when')
            if when and (when[0] in inapplicable or when[0] in choices and not picker.condition_matches(choices[when[0]]['value'],when[1])):
                inapplicable.add(field['id'])
                continue
            choice=field.get('documented_choice')
            if choice and all(fact_id in facts for fact_id in choice['fact_ids']):
                choices[field['id']]={**choice,'field':field}
                continue
            remaining.append({key:value for key,value in field.items()
                if key!='documented_choice' and (key!='when' or when[0] not in choices)})
        plan_fields={'location'} if q['requirement_id']=='shading.devices' and plan_choices(guidance.question_references(prepared,q,evidence)) else set()
        open_fields[q['id']]=picker.manual_source_fields(q['requirement_id'],remaining,
            known_datasets={entry['field']['dataset'] for entry in choices.values()},
            known_frame_field=next((key for key,entry in choices.items() if entry['field']['dataset']=='frame_material'),None),
            assembly=picker.opening_assembly(q['requirement_id'],q['part']),direct_plan_fields=plan_fields)
        locked[q['id']]=choices
    return open_fields, locked


def default_opening_choices(entry,fields=(),documented=None):
    """Derive missing-parameter candidates also for answers saved before this policy.

    This is read-only: the user's frame/glazing choices and immutable answer
    source remain intact. Unknown visible properties never invent a material.
    """
    chosen=copy.deepcopy(entry.get('chosen_values',[]))
    requirement=entry['question'].get('requirement_id')
    if requirement not in picker.OPENING_REQUIREMENTS:return chosen
    metadata={field['id']:field for field in fields}
    selections={**(documented or {}),**{field['field_id']:field['option']['id'] for field in chosen
                if field.get('mode')=='choice' and field.get('option',{}).get('id')}}
    frames=[field['field_id'] for field in chosen if field.get('dataset')=='frame_material' and field.get('mode')=='choice']
    for index,item in enumerate(chosen):
        if item.get('mode')!='choice' or item.get('dataset') not in ('frame_material','glazing_type','door_type','gate_type'):
            continue
        key=item.get('option',{}).get('id')
        if not key:continue
        field={**metadata.get(item['field_id'],{}),'id':item['field_id'],'label':item['label'],
               'dataset':item['dataset'],'manual_input':item.get('basis')=='user_selection'}
        if field['dataset']=='glazing_type':
            field.setdefault('thermal_assembly',item.get('thermal_estimate',{}).get('assembly')
                             or picker.opening_assembly(requirement,entry['question'].get('part','')))
            if not field.get('frame_field'):
                # A single field is unambiguous. Multiple types must have the
                # explicit field linkage from the form; never borrow a frame.
                if len(frames)==1:field['frame_field']=frames[0]
        chosen[index]={**item,**choice_entry(field,key,selections)}
    return chosen


OPENING_PROPERTY_ALIASES={
    'window_uw':{'window_uw','window_u'},'door_ud':{'door_ud','door_u'},
    'glass_solar_transmittance':{'glass_solar_transmittance','g_glass'},
    'glazing_fraction':{'glazing_fraction','glazed_fraction'},
}


def covered_opening_properties(doc,question,report):
    """Keep sourced values/conflicts and already assessed estimates ahead of defaults."""
    requirement=question.get('requirement_id')
    if requirement not in picker.OPENING_REQUIREMENTS:return set()
    row=next((row for row in report['rows'] if row['id']==requirement),None)
    reviewed=set()
    if row and row['reviewed']:
        reviewed={key for finding in row['findings'] if finding['part']==question['part'] for key in finding['fact_ids']}
    assets={asset['id']:asset.get('sha256') for asset in doc.evidence}
    covered=set()
    for fact in (doc.source_data or {}).get('facts',[]):
        if fact.get('actual_state') or fact.get('disposition')=='exclude' or fact.get('state')!=source_data.model_state(doc):continue
        if fact.get('status') not in ('documented','estimated','conflict'):continue
        # An amended answer invalidates its scoped review. Old estimates must
        # then be reconsidered, while declared product values still win.
        if fact.get('status')=='estimated' and fact['id'] not in reviewed:continue
        if fact.get('status')!='conflict' and type(fact.get('value')) not in (int,float):continue
        if any(assets.get(key)!=sha for key,sha in fact.get('source_hashes',{}).items()):continue
        if not any(link['requirement_id']==requirement and link['role']=='value' for link in fact.get('requirement_links',[])):continue
        if fact['id'] not in reviewed and fact.get('subject')!=question['part'] and fact.get('scope')!='whole_building':continue
        covered.update(prop for prop,aliases in OPENING_PROPERTY_ALIASES.items() if fact['property'] in aliases)
    return covered


def missing_opening_estimates(fields,covered,*,whole_fulfilled=False):
    out=[]
    for original in fields:
        field=copy.deepcopy(original)
        for name in ('reference_estimate','thermal_estimate'):
            if field.get(name,{}).get('property') in covered:field.pop(name,None)
        if (field.get('mode')=='estimate' and not whole_fulfilled) or field.get('reference_estimate') or field.get('thermal_estimate'):
            out.append(field)
    return out


def estimate_requests(doc, report=None):
    saved=ledger(doc)
    signature=external_signature(doc)
    current=saved.get('external_sha256')==signature and saved.get('model_state')==source_data.model_state(doc)
    answers=saved.get('answers',{}) if current else {}
    values={key:entry['value'] for key,entry in answers.items()}
    values.update({'gate-'+key:info['value'] for key,info in presence(doc).items() if info['documented']})
    requests=[]
    report=report if report is not None else intake_audit.state(doc)
    qs=questions(report,include_processing=True) if report['complete'] else saved.get('questions',[]) if current else []
    prepared=guidance.prepared_guidance(doc.id,signature) if qs else {}
    resolutions=prepared.get('condition_resolutions',{})
    visible_fields, locked=form_fields(doc,qs,prepared)
    facts=documented_facts(doc)
    for q in qs:
        if not active(q,values,resolutions):
            continue
        choices=locked[q['id']]
        derived=[]
        selections={key:entry['value'] for key,entry in choices.items()}
        selections.update((values.get(q['id']) or {}).get('selections',{})
                          if isinstance(values.get(q['id']),dict) else {})
        for field_id,choice in choices.items():
            field=choice['field']
            if field.get('when') and not picker.condition_matches(selections.get(field['when'][0]),field['when'][1]):
                continue
            entry=choice_entry(field,choice['value'],selections)
            if entry.get('reference_estimate') or entry.get('thermal_estimate'):
                derived.append(dict(**entry,fact_ids=choice['fact_ids'],
                    source_refs=[ref for fact_id in choice['fact_ids'] for ref in facts[fact_id]['source_refs']]))
        if derived:
            derived=missing_opening_estimates(derived,covered_opening_properties(doc,q,report))
        if derived:
            requests.append(dict(question=question_data(q),asset_id=derived[0]['source_refs'][0]['asset_id'],
                fields=derived,source_state=questionnaire_source_state(doc)))
    for entry in answers.values():
        if entry.get('pending') or not active(entry['question'],values,resolutions):continue
        question=entry['question']
        fields=default_opening_choices(entry,visible_fields.get(question['id'],[]),
            {key:item['value'] for key,item in locked.get(question['id'],{}).items()})
        covered=covered_opening_properties(doc,question,report)
        required={'door_ud' if question.get('requirement_id')=='openings.doors' else 'window_uw',
                  'glass_solar_transmittance','glazing_fraction'}
        whole_fulfilled=question.get('requirement_id') in picker.OPENING_REQUIREMENTS and required<=covered
        fields=missing_opening_estimates(fields,covered,whole_fulfilled=whole_fulfilled)
        explicit=isinstance(entry['value'],dict) and entry['value'].get('use_estimate') is True
        if fields or explicit and not whole_fulfilled:
            requests.append(dict(question=entry['question'],asset_id=entry['asset_id'],fields=fields,
                **({'known_values':copy.deepcopy(entry.get('chosen_values',[])),
                    'known_answer':copy.deepcopy(entry['value']['known_answer'])} if explicit and entry['value'].get('known_answer') else {})))
    return requests

def editable_saved_questions(saved, answers, current, evidence):
    """Keep answered questions editable after their findings leave the active audit."""
    ids={q['id'] for q in current}
    result=[]
    for question in saved.get('questions',[]):
        qid=question['id']
        if qid in ids or qid not in answers or question['requirement_id'] not in intake_audit.coverage.INDEX:
            continue
        refs=question.get('references',[])
        # Older answers have stable original asset IDs. Newer snapshots also
        # bind the original bytes, including marked pages used for selection.
        if any(ref['asset_id'] not in evidence
               or not 1 <= ref['page'] <= (evidence[ref['asset_id']].get('pages') or 1)
               or ref.get('sha256') and ref['sha256']!=evidence[ref['asset_id']].get('sha256')
               for ref in refs):
            continue
        result.append({**question,'saved_only':True})
        ids.add(qid)
    return result


def state(doc, include_legacy_hash=False):
    report=intake_audit.state(doc);saved=ledger(doc);signature=external_signature(doc)
    available=report['complete'] or bool(saved.get('external_sha256')==signature and 'questions' in saved)
    model_state=source_data.model_state(doc)
    estimates={f['id'] for f in (doc.source_data or {}).get('facts',[]) if f.get('status')=='estimated'
               and f.get('state')==model_state and f.get('disposition')=='use' and f.get('value') is not None}
    qs=questions(report) if report['complete'] else copy.deepcopy(saved.get('questions', [])) if available else []
    prepared=guidance.prepared_guidance(doc.id,signature) if qs else {}
    resolutions=prepared.get('condition_resolutions',{})
    supplied_estimates={source_data.digest([row['id'],finding['part'],finding['missing']])[:24]
        for row in report['rows'] if row['reviewed'] and not row.get('stale')
        for finding in row['findings'] if finding['status']=='estimated' and estimates.intersection(finding['fact_ids'])}
    answers=saved.get('answers', {}) if saved.get('model_state',source_data.model_state(doc))==source_data.model_state(doc) else {}
    from .intake_technologies import reported_presence
    for condition,response in reported_presence(doc).items():
        key='gate-'+condition
        if key in answers and answers[key].get('created','')>=response.get('created',''):continue
        prop,label,group=GATES[condition]
        answers[key]=dict(question=dict(id=key,type='presence',condition=condition,property=prop,label=label,group=group,part='Celá hodnocená budova',route='owner'),
            value=True if response['presence']=='yes' else False if response['presence']=='no' else None,
            asset_id=response['asset_id'],created=response['created'],basis='technology_inventory')
    known=presence(doc)
    for question in qs:
        if known.get(question.get('condition'),{}).get('conflict'):question['presence_conflict']=True
    # Preserve dormant follow-ups after an owner answered no; switching to yes
    # must restore them without having to rediscover them in another AI run.
    if report['complete'] and saved.get('external_sha256')==signature:
        ids={q['id'] for q in qs}
        qs += [q for q in saved.get('questions', []) if q['id'] not in ids and q.get('condition') in GATES
               and answers.get('gate-'+q['condition'], {}).get('value') is False]
    conditions={q['condition'] for q in qs if q.get('condition') in GATES}
    conditions.update(row['condition'] for row in report['rows'] if row['reviewed'] and not row.get('stale')
        and row['condition'] in GATES and any(f['status'] not in ('documented','not_applicable') for f in row['findings']))
    if saved.get('external_sha256')==signature:conditions.update(saved.get('conditions',[]))
    conditions.update(PRESENCE_ROWS[q['requirement_id']] for q in qs if q['requirement_id'] in PRESENCE_ROWS)
    conditions.update(k[5:] for k in answers if k.startswith('gate-') and k[5:] in GATES)
    for question in qs:
        if question.get('condition') in GATES and question['status']=='conflict':
            known[question['condition']]=dict(value=True,documented=True,conflict=True)
    gates=[]
    for condition in GATES:
        if condition not in conditions or condition in resolutions: continue
        prop,label,group=GATES[condition]
        gates.append(dict(id='gate-'+condition, type='presence', condition=condition, property=prop,
            label=label, group=group, part='Celá hodnocená budova', route='owner',
            known=known[condition], help='Ano = alespoň v části budovy. Ne = nikde v hodnocené budově. Nevím ponechá údaj otevřený.'))
    evidence={asset['id']:asset for asset in doc.evidence}
    if report['complete']:
        qs.extend(editable_saved_questions(saved,answers,qs,evidence))
    identity_location=map_identity(doc)
    if identity_location:
        for question in qs:
            if question['requirement_id']!='identity.address' or question.get('status')=='conflict':continue
            previous=answers.get(question['id'])
            if previous and previous.get('basis')!='user_map_selection':continue
            answers[question['id']]=dict(question=question_data(question),value=dict(use_map_location=True,location_sha256=identity_location['location_sha256']),
                selected_location=identity_location,basis='user_map_selection',created=identity_location.get('created'),asset_id=identity_location.get('asset_id'))
    # Presence and scope are distinct: a known yes must not erase missing zone coverage.
    payload=dict(available=available, project_id=doc.id, revision=doc.revision,
        external_sha256=signature, questions=[question_data(q) for q in qs], gates=gates, answers=answers,
        pending_analysis=available and (not report['complete'] or bool(pending_entries(doc))), audit_complete=report['complete'],
        message='' if available else 'Nejprve dokončete rozbor všech dodaných podkladů.',
        opening_estimate_policy=picker.OPENING_ESTIMATE_POLICY)
    instructions=prepared.get('instructions',{})
    fields,locked=form_fields(doc,qs,prepared)
    references={q['id']:guidance.question_references(prepared,q,evidence) for q in qs}
    for question in qs:
        qid=question['id']
        if any(field['dataset']=='plan_regions' for field in fields[qid]):
            references[qid]=annotations.references(doc,question,references[qid])
            instructions={**instructions,qid:'Vyberte režim vytápění a klikněte na připravené plochy místností v půdorysu. '
                'Nevybrané prostory zůstávají nezjištěné; známé funkce místností zachováme.'
                if question['requirement_id']=='zones.use' else instructions.get(qid) or question.get('instruction') or guidance.fallback_instruction(question,model_state)}
    prepared_regions={q['id']:annotations.prepared(doc,q['id'],references[q['id']]) for q in qs}
    plan_options={}
    for q in qs:
        qid=q['id']
        marks=plan_choices(references[qid])
        if q['requirement_id']=='shading.devices' and marks:
            location=next((field for field in fields[qid] if field['id']=='location' and field['dataset']=='source'),None)
            if location:
                location.update(dataset='plan_elements',label='Vyberte ve výkresu prvky, které mají stínění')
                if location.get('when') in (None,['present','yes']):
                    ordered=fields[qid]
                    ordered.remove(location)
                    index=next((i+1 for i,field in enumerate(ordered) if field['id']=='present'),0)
                    ordered.insert(index,location)
        if any(field['dataset']=='plan_elements' for field in fields[qid]):
            plan_options[qid]=marks
    catalogue={field['dataset']:picker.DATASETS[field['dataset']] for group in fields.values() for field in group}
    # The selectable structure is part of the guarded form, display guidance is not.
    legacy_hash=source_data.digest(payload) if include_legacy_hash else None
    payload['questionnaire_sha256']=source_data.digest({**payload,'picker_fields':fields,'picker_catalogue':catalogue,
        'documented_choices':locked,'condition_resolutions':resolutions,'answer_format':'closed-v3',
        'annotation_references':{q['id']:references[q['id']] for q in qs if any(f['dataset']=='plan_regions' for f in fields[q['id']])},
        'prepared_regions':{key:value for key,value in prepared_regions.items() if value},
        **({'plan_options':plan_options} if plan_options else {})})
    for group in fields.values():
        for field in group:
            if rule:=picker.numeric_input(field):
                field['numeric_input']=rule
            if field['dataset']=='decision_date':
                field['date_max']=picker.decision_date_max().isoformat()
    for question in qs:
        if question['requirement_id']=='identity.address':
            instructions={**instructions,question['id']:(
                'Budova je určena uloženým výběrem na mapě. Při zpracování doplníme adresní a katastrální údaje podle tohoto bodu; stejnou budovu znovu nedokládejte souborem.'
                if identity_location else 'Určete hodnocenou budovu na mapě. Pokud už máte doklad s její adresou nebo parcelami, můžete jej připojit místo výběru v mapě.')}
            if question.get('status')=='conflict':
                instructions[question['id']]='Výběr budovy na mapě porovnejte s rozpornými podklady. '+(prepared.get('instructions',{}).get(question['id']) or question.get('instruction') or guidance.fallback_instruction(question,model_state))
        if any(field.get('manual_available') for field in fields[question['id']]):
            if equipment.supported(question['requirement_id']):
                text=(f'Pro část „{question["part"]}“ nahrajte fotografii štítku nebo technický list přímo zde, '
                      'vyberte již nahraný podklad, nebo vyplňte známé parametry ručně. Každé odlišné zařízení přidejte zvlášť; neznámé údaje nechte prázdné.')
            elif question['requirement_id']=='shading.devices':
                text=(f'Pro část „{question["part"]}“ vyplňte rozsah a ovládání žaluzií, rolet nebo jiných clon pomocí tlačítka „Vyplnit formulář“, '
                      'nebo vyberte podklad. Pokud přesný rozsah neznáte, zvolte „Nevím“; jednotlivá okna se přiřadí při kontrole modelu.')
            else:
                text=(f'Pro část „{question["part"]}“ vyberte podklad, nebo známé vlastnosti vyplňte přímo z nabídky. '
                      'Stačí rozpoznatelné vnější vlastnosti. Chybějící tepelné a solární parametry doplníme označeným typovým odhadem; doložené hodnoty mají přednost.')
            instructions={**instructions,question['id']:text}
        if question['requirement_id']!='purpose.assessment':
            continue
        qid=question['id']
        datasets={field['dataset'] for field in fields[qid]}
        if 'purpose' in datasets:
            instructions={**instructions,qid:PURPOSE_AND_STATE_INSTRUCTION if 'building_state' in datasets else PURPOSE_INSTRUCTION}
    payload['picker_catalogue']=catalogue
    payload['condition_resolutions']=resolutions
    payload['source_state']=questionnaire_source_state(doc)
    if include_legacy_hash:payload['legacy_questionnaire_sha256']=legacy_hash
    payload['answer_documents']=[dict(asset_id=e['id'],filename=e['filename'],pages=e.get('pages') or 1,
                                      sha256=e.get('sha256'),question_id=e.get('owner_question_id'),field_id=e.get('owner_field_id'),
                                      preview_url=f'/api/projects/{doc.id}/assets/{e["id"]}/preview?page=1' if e.get('preview') else None) for e in doc.evidence
                                 if not e.get('generated') and (not e.get('owner_questionnaire') or e.get('owner_attachment')) and not e.get('actual_state_photo')
                                 and e['kind'] in ('document','floorplan','photo')]
    payload['questions']=[dict(q,instruction=instructions.get(q['id']) or q.get('instruction')
                               or guidance.fallback_instruction(q,model_state),estimate_allowed=estimate_allowed(q),
                               hidden=q['requirement_id']=='shading.obstacles' or q['id'] in supplied_estimates
                                   or q['id'] in prepared.get('hidden_questions',[]) or bool(locked[q['id']] and not fields[q['id']]),
                               requested_values=prepared.get('requested_values',{}).get(q['id'],q['missing']),
                               picker_fields=fields[q['id']],
                               prepared_regions=prepared_regions[q['id']],
                               documented_choices={key:item['value'] for key,item in locked[q['id']].items()},
                               references=references[q['id']],**({'map_identity':identity_location} if q['requirement_id']=='identity.address' else {})) for q in qs]
    payload['gates']=[dict(g,instruction=guidance.GATE_INSTRUCTIONS[g['condition']],estimate_allowed=True) for g in gates]
    return payload

def attachment_context(doc,revision,questionnaire_sha256,question_id,field_id):
    if doc.revision!=revision:raise ValueError('Konflikt revizí: obnovte formulář před nahráním.')
    form=state(doc)
    if not form['available'] or form['questionnaire_sha256']!=questionnaire_sha256:raise ValueError('Otázky se změnily. Obnovte formulář před nahráním.')
    question=next((q for q in form['questions'] if q['id']==question_id and not q['hidden']),None)
    if question is None:raise ValueError('Otázka již není aktuální.')
    if field_id and not any(f['id']==field_id and f['dataset']!='decision_date' for f in question['picker_fields']):
        raise ValueError('Podklad nepatří do tohoto pole otázky.')
    return form,question


def attach(doc,revision,questionnaire_sha256,question_id,field_id,assets):
    form,question=attachment_context(doc,revision,questionnaire_sha256,question_id,field_id)
    out=doc.model_copy(deep=True);saved=ledger(doc)
    intake_audit.preserve_review_scopes(doc,out)
    hashes={e['id']:e.get('sha256') for e in doc.evidence}
    saved.update(external_sha256=form['external_sha256'],model_state=source_data.model_state(doc),
        questions=[{**question_data(q),'instruction':q['instruction'],'references':[{**r,'sha256':hashes[r['asset_id']]} for r in q['references']]} for q in form['questions']],
        conditions=[g['condition'] for g in form['gates']])
    for asset in assets:
        out.evidence.append({**asset,'owner_questionnaire':True,'owner_attachment':True,'owner_question_id':question_id,
            'owner_field_id':field_id,'owner_part':question['part'],'owner_requirement_ids':[question['requirement_id']]})
        saved.setdefault('asset_ids',[]).append(asset['id'])
    out.intake_flow={**(out.intake_flow or {}),'questionnaire':saved}
    return out


def active(q, values, resolutions=None):
    if q.get('presence_conflict'):return True
    resolver=(resolutions or {}).get(q.get('condition'))
    if resolver and q['id']!=resolver['question_id']:
        answer=values.get(resolver['question_id'])
        if isinstance(answer,PickerSelection):
            answer=answer.model_dump()
        selections=answer.get('selections',{}) if isinstance(answer,dict) else {}
        return selections.get(resolver['field_id']) in resolver['present_options']
    if resolver:
        return True
    return q['type']=='presence' or not q.get('condition') or q['condition'] not in GATES or values.get('gate-'+q['condition']) is True

def answer_document(value, documents):
    doc=documents.get(value.asset_id)
    if doc is None or value.page>doc['pages']:
        raise ValueError('Vyberte platný podklad a jeho stranu.')
    return dict(asset_id=value.asset_id,filename=doc['filename'],page=value.page,sha256=doc['sha256'])


def choice_entry(field,key,selections):
    entry=dict(field_id=field['id'],label=field['label'],dataset=field['dataset'])
    manual=field.get('manual_input',False)
    if manual:entry['basis']='user_selection'
    rule=field.get('numeric_input')
    if rule and type(key) in (int,float):
        option=picker.number_option(rule,key)
    else:
        option=picker.selected_option(field['dataset'],key) if key not in (picker.ESTIMATE,picker.SOURCE) else None
    if option:
        if field.get('thermal_assembly'):
            frame=selections.get(field.get('frame_field'))
            entry['thermal_estimate']=picker.glazing_thermal_estimate(field['thermal_assembly'],key,frame)
        estimate=option.get('reference_estimate')
        if estimate:
            entry['reference_estimate']=copy.deepcopy(estimate)
            entry['reference_estimate'].setdefault('uncertainty',
                'Typová hodnota pro uvedený druh; skutečný výrobek a geometrie mohou být odlišné. Doložené parametry mají přednost.')
        entry.update(mode='choice',option={k:v for k,v in option.items() if k!='reference_estimate'})
        if manual and (entry.get('reference_estimate') or entry.get('thermal_estimate')):
            entry['estimate_policy']=picker.OPENING_ESTIMATE_POLICY
    return entry


def selected_values(value, fields, allow_estimate, documents, documented=None, marks=None,refs=(),candidates=(),*,partial=False):
    active_fields=picker.relevant_fields(fields,value.selections)
    allowed={field['id'] for field in active_fields}
    selected=set(value.selections)
    if not active_fields or selected-allowed or not partial and selected!=allowed:
        raise ValueError('Vyberte odpověď pro každé zobrazené pole.')
    if {key for key,option in value.selections.items() if option==picker.SOURCE}!=set(value.documents):
        raise ValueError('Ke každému údaji z podkladu vyberte soubor a jeho stranu.')
    chosen=[]
    selections={**(documented or {}),**value.selections}
    for field in active_fields:
        if partial and (field['id'] not in value.selections or value.selections[field['id']]==''):continue
        key=value.selections[field['id']]
        if isinstance(key,equipment.Selection):
            if field['dataset']!='equipment':raise ValueError('Parametry zařízení patří jen do formuláře zařízení.')
            chosen.append(equipment.chosen(key,field,allow_partial=partial));continue
        if isinstance(key,annotations.Selection):
            if field['dataset']!='plan_regions':raise ValueError('Vyznačení patří jen do pole podkladu.')
            chosen.append(annotations.chosen(key,field,refs,documents,candidates))
            continue
        if isinstance(key,list):
            if field['dataset']!='plan_elements' or not key or len(set(key))!=len(key) or not all(k in (marks or {}) for k in key):
                raise ValueError('Vyberte platné vyznačené prvky v půdorysu.')
            chosen.append(dict(field_id=field['id'],label=field['label'],dataset=field['dataset'],
                               mode='plan',elements=[marks[k] for k in key]))
            continue
        entry=choice_entry(field,key,selections)
        if partial and field.get('numeric_input') and equipment.unknown_number(key):
            chosen.append(dict(**entry,mode='unknown',value=None,unknown_input=key));continue
        if key==picker.MANUAL and field.get('manual_available') and field['dataset']=='source':
            chosen.append(dict(**entry,mode='manual',basis='user_selection'))
        elif key==picker.UNKNOWN and field.get('unknown_allowed'):
            chosen.append(dict(**entry,mode='unknown',value=None))
        elif key==picker.ESTIMATE and allow_estimate and not field.get('option_ids') and not field.get('manual_input'):
            chosen.append(dict(**entry,mode='estimate'))
        elif key==picker.SOURCE:
            if field['dataset']=='decision_date':
                raise ValueError('Rozhodné datum zadejte přímo do formuláře.')
            chosen.append(dict(**entry,mode='document',document=answer_document(value.documents[field['id']],documents)))
        else:
            direct_number=field.get('numeric_input') and type(key) in (int,float)
            if 'option' not in entry or field.get('option_ids') and not direct_number and key not in field['option_ids']:
                raise ValueError('Vyberte možnost z nabídky nebo připojte podklad.')
            chosen.append(entry)
    return chosen

def record(doc, body, *, defer=False):
    if body.revision!=doc.revision: raise ValueError('Konflikt revizí: obnovte formulář.')
    s=state(doc,include_legacy_hash=True)
    compatible_gate_draft=(s['legacy_questionnaire_sha256']==body.questionnaire_sha256
        and all(a.question_id.startswith('gate-') for a in body.answers))
    if not s['available'] or (s['questionnaire_sha256']!=body.questionnaire_sha256 and not compatible_gate_draft):
        raise ValueError('Podklady nebo otázky se změnily. Obnovte formulář.')
    ids=[a.question_id for a in body.answers]
    if len(set(ids))!=len(ids): raise ValueError('Duplicitní odpověď.')
    catalog={q['id']:question_data(q) for q in s['questions']+s['gates'] if not q.get('hidden')}
    for q in s['questions']:
        if q['id'] in catalog:
            catalog[q['id']]['missing']=q['requested_values']
    fields={q['id']:q['picker_fields'] for q in s['questions']}
    references={q['id']:q['references'] for q in s['questions']}
    candidates={q['id']:q['prepared_regions'] for q in s['questions']}
    documented={q['id']:q['documented_choices'] for q in s['questions']}
    documents={d['asset_id']:d for d in s['answer_documents']}
    metadata={}
    values={k:v['value'] for k,v in s['answers'].items()}
    values.update({g['id']:g['known']['value'] for g in s['gates'] if g['known']['documented']})
    for a in body.answers:
        q=catalog.get(a.question_id)
        if not q: raise ValueError('Otázka již není aktuální: '+a.question_id)
        if q['type']=='presence' and q['known']['documented']:
            raise ValueError('Přítomnost již dokládají zdroje; případný rozpor doplňte jako nový podklad.')
        if isinstance(a.value,EstimateSelection):
            if not estimate_allowed(q):raise ValueError('Tento údaj vyžaduje skutečné potvrzení.')
            known=a.value.known_answer
            if known and q['type']=='presence':raise ValueError('Přítomnost zařízení nelze potvrdit neúplným odhadem.')
            if isinstance(known,DocumentSelection):
                metadata[a.question_id]=dict(selected_document=answer_document(known.document,documents))
            elif isinstance(known,PickerSelection):
                metadata[a.question_id]=dict(chosen_values=selected_values(known,fields[a.question_id],True,documents,
                    documented[a.question_id],plan_choices(references[a.question_id]),references[a.question_id],candidates[a.question_id],partial=True))
        elif q['type']=='presence':
            if a.value is not None and type(a.value) is not bool: raise ValueError('Vyberte Ano nebo Ne.')
        elif isinstance(a.value,MapSelection):
            location=map_identity(doc)
            if q['requirement_id']!='identity.address' or not location or location['location_sha256']!=a.value.location_sha256:
                raise ValueError('Vyberte aktuální uloženou polohu hodnocené budovy.')
            metadata[a.question_id]=dict(selected_location=location,basis='user_map_selection')
        elif isinstance(a.value,DocumentSelection):
            metadata[a.question_id]=dict(selected_document=answer_document(a.value.document,documents))
        elif isinstance(a.value,PickerSelection):
            metadata[a.question_id]=dict(chosen_values=selected_values(a.value,fields[a.question_id],estimate_allowed(q),documents,
                                                                       documented[a.question_id],plan_choices(references[a.question_id]),references[a.question_id],candidates[a.question_id]))
        else:
            raise ValueError('Vyberte možnosti nebo podklad z nabídky.')
        values[a.question_id]=a.value
    for a in body.answers:
        if catalog[a.question_id]['type']!='presence' and not active(catalog[a.question_id], values,s['condition_resolutions']):
            raise ValueError('Podrobnosti vyplňte až po potvrzení přítomnosti zařízení.')
    out=doc.model_copy(deep=True);l=ledger(doc);created=store.now()
    entries=[dict(question=catalog[a.question_id],value=a.value.model_dump(exclude_none=True) if isinstance(a.value,Model) else a.value,
                  **metadata.get(a.question_id,{}))
             for a in body.answers]
    if l.get('model_state',source_data.model_state(doc))!=source_data.model_state(doc):
        l.setdefault('history',[]).extend(l.get('answers',{}).values());l['answers']={}
    source_hashes={e['id']:e.get('sha256') for e in doc.evidence}
    l.update(external_sha256=s['external_sha256'],questions=[
        {**question_data(q),'instruction':q['instruction'],
         'references':[{**ref,'sha256':source_hashes[ref['asset_id']]} for ref in q['references']]}
        for q in s['questions']],model_state=source_data.model_state(doc),
             conditions=[g['condition'] for g in s['gates']])
    asset_id=None if defer else publish_entries(doc,out,l,entries,created)
    for entry in entries:
        key=entry['question']['id'];previous=l.setdefault('answers',{}).get(key)
        if previous and not previous.get('pending'):l.setdefault('history',[]).append(previous)
        l['answers'][key]=dict(**entry,created=created,**({'pending':True} if defer else {'asset_id':asset_id}))
    out.intake_flow={**(out.intake_flow or {}),'questionnaire':l}
    return out


def publish_entries(doc,out,answers,entries,created):
    asset_id=uuid4().hex
    raw=('Doplnění vlastníka / správce pro PENB\n'
         'Jde o sdělení zadavatele, nikoli odborné přijetí parametrů.\n'
         'null znamená NEVÍM, false znamená výslovně NENÍ v celé hodnocené budově.\n'
         '{"use_estimate": true} je volba náhradního údaje, bez tvrzení o skutečnosti nebo konkrétní hodnotě.\n'
         'known_answer a chosen_values u požadavku na odhad zachovávají již zadané známé údaje; odhad doplňuje jen chybějící hodnoty a nepřepisuje doložené údaje ani rozpory.\n'
         'unknown_inputs a unknown_input zachovávají původní zápis typu pomlčka či není určeno; nejde o číselnou hodnotu, nulu ani výpočtový vstup.\n'
         'chosen_values jsou samostatná pole; mode=choice obsahuje zvolenou hodnotu a případnou jednotku, mode=estimate je požadavek na odhad, mode=document a selected_document odkazují na konkrétní zdrojovou stranu.\n'
         'mode=manual a mode=choice s basis=user_selection jsou zadané vnější vlastnosti; mode=unknown ponechává sdělovanou vlastnost nezjištěnou.\n'
         'mode=equipment s basis=user_entry je ruční přepis parametrů konkrétních zařízení; parametry obsahují jednotky a missing_fields výslovně nezjištěné údaje. missing_fields nejsou univerzálně povinné parametry: potřebnost posuď podle skutečného druhu zařízení a metody. Nejde o odborné přijetí ani automatickou účinnost nebo COP. Fotografie štítků jsou samostatné původní podklady s vazbou owner_question_id/owner_field_id.\n'
         'U oken a dveří platí obecné pravidlo: chybějící U, g a podíl prosklení se doplní samostatně označeným typovým odhadem podle známého typu, bez další žádosti vlastníka. Doloženou hodnotu ani rozpor nelze nahradit odhadem. Odhad není měření ani odborné přijetí.\n'
         'mode=plan uvádí jednotlivé zvolené výskyty prvků, jejich zdrojové strany a souřadnice v půdorysu.\n'
         'mode=regions ukládá volby ploch v podkladu se souřadnicemi 0–1 celé strany a zdrojovým hashem. U candidate_id a scope=identified_space se režim vztahuje k celé identifikované místnosti/prostoru; polygon je pouze připravená klikací plocha (selection_geometry_only), nikoli metrický obrys nebo výměra. Ručně nakreslené plochy bez candidate_id platí pro vyznačený rozsah. Nevybrané prostory zůstávají nezjištěné. Příprava obrysu neurčuje vytápění, měření ani odborné přijetí.\n'
         'reference_estimate je odvozený odhad, případně požadavek na dohledání hodnoty pro zvolený materiál. Doložený výrobkový údaj má přednost.\n'
         'thermal_estimate se týká prostupu tepla celou sestavou. Převzetí platné doložené hodnoty má přednost i zde.\n'
         'Novější odpověď na stejné question.id nahrazuje předchozí sdělení; originály zůstávají.\n'
         +json.dumps(dict(created=created, state=answers['model_state'], answers=entries),ensure_ascii=False,indent=2)+'\n').encode()
    filename='odpovedi-penb-'+asset_id[:8]+'.txt';folder=store.DATA/'evidence'/doc.id/asset_id
    folder.mkdir(parents=True);(folder/filename).write_bytes(raw)
    intake_audit.preserve_review_scopes(doc,out)
    out.evidence.append(dict(id=asset_id,filename=filename,kind='document',pages=1,sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),created=created,owner_questionnaire=True,owner_requirement_ids=sorted(intake_audit.answer_requirements(entries))))
    answers.setdefault('asset_ids',[]).append(asset_id)
    return asset_id


def publish_pending(doc):
    out=doc.model_copy(deep=True);l=ledger(doc)
    pending=[entry for entry in l.get('answers',{}).values() if entry.get('pending')]
    if not pending:
        return doc
    values={key:entry['value'] for key,entry in l['answers'].items()}
    values.update({'gate-'+key:info['value'] for key,info in presence(doc).items() if info['documented']})
    resolutions=guidance.prepared_guidance(doc.id,l['external_sha256']).get('condition_resolutions',{})
    entries=[{**{k:v for k,v in entry.items() if k not in ('pending','created')},
              'applies_at_submission':active(entry['question'],values,resolutions)} for entry in pending]
    asset_id=publish_entries(doc,out,l,entries,store.now())
    for entry in pending:
        entry.pop('pending')
        entry['asset_id']=asset_id
    out.intake_flow={**(out.intake_flow or {}),'questionnaire':l}
    return out
