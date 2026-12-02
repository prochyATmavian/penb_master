"""Persistent input questions and review receipts, never normative approval.

Answers are evidence to transfer with the existing source/input tools. Recording
an answer or 'unknown' never writes a calculational value or closes its blocker.
"""
import copy, hashlib
from pathlib import Path
from typing import Literal
from uuid import uuid4
from pydantic import Field, JsonValue, model_validator
from .models import Model
from . import penb, store
from .source_data import Source

VERSION = 'penb-input-questions-1'
IMPLEMENTATION_SHA256 = hashlib.sha256(b'\n'.join(
    Path(__file__).with_name(name).read_bytes() for name in ['penb_questions.py','penb_workflow.py'])).hexdigest()


class Event(Model):
    question_id: str
    context_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    status: Literal['asked', 'answered', 'unknown', 'conflict']
    note: str = Field(min_length=10, max_length=4000)
    answer: JsonValue = None
    source_refs: list[Source] = Field(default_factory=list, max_length=30)

    @model_validator(mode='after')
    def coherent(self):
        if self.status == 'answered' and self.answer is None:
            raise ValueError('Odpověď vyžaduje skutečnou hodnotu; nevím patří do unknown.')
        if self.status in ['asked', 'unknown'] and self.answer is not None:
            raise ValueError('Dotaz a nevím nepřisuzují neznámému údaji hodnotu.')
        if self.status == 'conflict' and (not isinstance(self.answer, list) or len(self.answer) < 2):
            raise ValueError('Rozpor zachová alespoň dvě rozporné odpovědi a jejich původ v poznámce či zdrojích.')
        return self


class RecordRequest(Model):
    revision: int
    events: list[Event] = Field(min_length=1, max_length=100)


class AcceptanceRequest(Model):
    revision: int
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    critical_operand_paths: list[str] = Field(min_length=1, max_length=5000)
    reviewer_role: Literal['agent', 'user']
    note: str = Field(min_length=20, max_length=4000)
    acknowledgement: Literal['input_review_only_not_normative_acceptance']


class StoredEvent(Event):
    id: str
    created: str
    recorded_revision: int
    group: str
    path: str
    question: str
    kind: str
    source_hashes: dict[str,str]

    @model_validator(mode='after')
    def hashes(self):
        if set(self.source_hashes)!={r.asset_id for r in self.source_refs}:
            raise ValueError('Otisky odpovědi musí přesně pokrýt její zdroje.')
        return self


class StoredAcceptance(Model):
    id: str = Field(min_length=1)
    accepted_at: str
    accepted_input_revision: int = Field(ge=0)
    receipt_revision: int = Field(ge=1)
    snapshot_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    critical_operand_paths: list[str] = Field(min_length=1,max_length=5000)
    reviewer_role: Literal['agent','user']
    note: str = Field(min_length=20,max_length=4000)
    scope: Literal['building_inputs_only']
    normative_engine_accepted: Literal[False]

    @model_validator(mode='after')
    def coherent(self):
        if self.receipt_revision!=self.accepted_input_revision+1:
            raise ValueError('Záznam přijetí musí navazovat na přesnou přijatou vstupní revizi.')
        if len(self.critical_operand_paths)!=len(set(self.critical_operand_paths)) or any(not path for path in self.critical_operand_paths):
            raise ValueError('Záznam přijetí musí obsahovat jedinečný seznam kritických operandů.')
        return self


class Ledger(Model):
    version: Literal['penb-input-questions-1'] = VERSION
    events: list[StoredEvent] = Field(default_factory=list,max_length=2000)
    acceptances: list[StoredAcceptance] = Field(default_factory=list,max_length=1000)

    @model_validator(mode='after')
    def unique(self):
        for rows in [self.events,self.acceptances]:
            if len({r.id for r in rows})!=len(rows):
                raise ValueError('Duplicitní ID v evidenci dotazů nebo přijetí.')
        return self


def schema():
    return dict(version=VERSION, implementation_sha256=IMPLEMENTATION_SHA256, storage='project.penb.question_ledger',
        record=RecordRequest.model_json_schema(), acceptance=AcceptanceRequest.model_json_schema(), ledger=Ledger.model_json_schema(),
        policy='Odpověď ani unknown neopravují vstup. Přijetí potvrzuje přesný seznam přenesených operandů dané revize; nepotvrzuje engine, normovou shodu, specialistu ani PENB.',
        can_issue=False)


def _ledger(doc):
    ledger=copy.deepcopy((doc.penb or {}).get('question_ledger') or dict(version=VERSION, events=[], acceptances=[]))
    if ledger.get('version') != VERSION or not isinstance(ledger.get('events'), list) or not isinstance(ledger.get('acceptances'), list):
        raise ValueError('Nepodporovaná nebo neplatná evidence dotazů PENB.')
    return Ledger.model_validate(ledger).model_dump(mode='json')


def _workflow(doc, workflow):
    if workflow is not None:
        return workflow
    from .penb_workflow import report
    return report(doc, include_question_lifecycle=False)


def _at(value, path):
    parts=path.split('.')
    for i,key in enumerate(parts):
        # Construction identifiers are opaque dictionary keys and may contain
        # dots; never reinterpret such an ID as another schema field.
        remaining='.'.join(parts[i:])
        if isinstance(value,dict) and remaining in value:
            return True,value[remaining]
        if not isinstance(value, dict) or key not in value:
            return False, None
        value=value[key]
    return True, value


def _subset(declared, actual):
    if isinstance(declared, dict):
        return isinstance(actual, dict) and all(k in actual and _subset(v, actual[k]) for k,v in declared.items())
    if isinstance(declared, list):
        return isinstance(actual, list) and len(actual)==len(declared) and all(_subset(a,b) for a,b in zip(declared,actual))
    if isinstance(declared, bool) or isinstance(actual, bool):
        return type(declared) is type(actual) and declared==actual
    return declared==actual


def operand_bindings(draft, field_sources, configuration):
    """Audit explicit source-owned values in the ACTUAL validated configuration.

    A structured operand is sealed as a whole. Added schema defaults are not
    claimed to have source evidence; only declared leaves are reconciled.
    """
    rows=[]
    for path,group in sorted(field_sources.items()):
        exists, declared=_at(draft,path)
        transferred, actual=_at(configuration,path)
        rows.append(dict(path='configuration.'+path, group=group,
            declared_value_sha256=penb.digest(declared) if exists else None,
            actual_value_sha256=penb.digest(actual) if transferred else None,
            transfer_verified=exists and transferred and _subset(declared,actual)))
    return dict(target='validated_working_configuration', operands=rows,
        ready=bool(rows) and all(r['transfer_verified'] for r in rows),
        schema_defaults_are_source_evidence=False, solver_execution_verified=False,
        meaning='Přenos deklarovaných hodnot do skutečné validované konfigurace; nikoli důkaz jejich odborné správnosti nebo provedení solveru.')


def _questions(doc, workflow):
    entries={}
    groups=workflow['building_inputs']
    for kind, rows in [('missing',groups['missing_parameters']), ('conflict',groups['conflicts'])]:
        for row in rows:
            entries[(row['group'],row['path'],kind)]=row['reason']
    covered={group for group,_,_ in entries}
    for blocker in groups['blockers']:
        code=blocker.get('code','')
        if code.startswith('input.') and code[6:] in penb.INDEX and code[6:] not in covered:
            group=code[6:]
            entries[(group,'inputs.'+group,'input')]=blocker.get('next_action') or blocker['detail']
    records=penb.input_map(doc)
    physical_sha=penb.digest(penb.physical(doc))
    # Newly supplied raw evidence may answer an existing unknown. Include its
    # hash before any event refers to it, avoiding a self-staling answer event.
    # Calculation receipts are outputs and cannot reopen input questions.
    assets={e['id']:e.get('sha256') for e in doc.evidence
        if not e.get('generated') and e.get('kind')!='penb_artifact'}
    result=[]
    for (group,path,kind),reason in sorted(entries.items()):
        record=records.get(group)
        context=dict(version=VERSION, methodology=penb.METHOD, implementation=penb.IMPLEMENTATION_SHA256,
            physical_sha256=physical_sha, group=group, record=record,
            sources=assets,
            source_data=doc.source_data if path=='source_data' else None)
        result.append(dict(question_id='pq-'+penb.digest([group,path,kind])[:24], group=group,
            path=path, kind=kind, question=reason, context_sha256=penb.digest(context),
            availability=(record or {}).get('availability','unknown')))
    return result


def _acceptance_payload(doc, workflow, transfer, questions, snapshot_sha, *, revision=None):
    """Canonical preview without calling state, also usable for saved receipts."""
    payload=dict(version=VERSION,project_id=doc.id,revision=doc.revision if revision is None else revision,
        snapshot_sha256=snapshot_sha,critical_operand_paths=[r['path'] for r in transfer['operands']],
        critical_operands=transfer['operands'],
        ready=workflow['building_inputs']['complete'] and transfer['ready'] and not questions,
        building_inputs_complete=workflow['building_inputs']['complete'],
        scope='building_inputs_only',normative_engine_accepted=False,can_issue=False)
    payload['preview_sha256']=penb.digest(payload)
    return payload


def state(doc, workflow=None):
    workflow=_workflow(doc,workflow); ledger=_ledger(doc)
    questions=_questions(doc,workflow); active={q['question_id']:q for q in questions}
    assets={e['id']:e.get('sha256') for e in doc.evidence}
    def event_current(event,question):
        return event['context_sha256']==question['context_sha256'] and all(assets.get(aid)==sha for aid,sha in event['source_hashes'].items())
    for question in questions:
        events=[e for e in ledger['events'] if e['question_id']==question['question_id']]
        context_events=[e for e in events if e['context_sha256']==question['context_sha256']]
        # A stale latest answer must not fall back to an older still-fresh
        # 'asked' event and accidentally suppress the renewed question.
        latest=context_events[-1] if context_events and event_current(context_events[-1],question) else None
        status=latest['status'] if latest else 'unasked'
        question.update(status='answered_pending_transfer' if status=='answered' else status,
            latest_event=latest, history_count=len(events),
            should_ask=latest is None and question['availability']!='unavailable',
            required_input_satisfied=False)
    history=[]
    for event in ledger['events']:
        question=active.get(event['question_id'])
        current=bool(question and event_current(event,question))
        history.append(dict(**event,current=current,issue_still_active=question is not None,
            resolution_status='still_active' if current else 'stale_context' if question else 'issue_no_longer_reported',
            resolution_is_normative_acceptance=False))
    transfer=workflow['calculation'].get('operand_transfer') or operand_bindings(
        workflow['calculation']['draft'], workflow['calculation']['field_sources'], workflow['calculation']['configuration'])
    semantic=dict(version=VERSION,question_implementation_sha256=IMPLEMENTATION_SHA256,input_sha256=workflow['input_sha256'],
        source_data_sha256=penb.digest(doc.source_data), operands=transfer['operands'],
        events_sha256=penb.digest(ledger['events']))
    snapshot_sha=penb.digest(semantic)
    previous=ledger['acceptances'][-1] if ledger['acceptances'] else None
    inspected=_acceptance_payload(doc,workflow,transfer,questions,snapshot_sha,
        revision=previous['accepted_input_revision']) if previous else None
    acceptance_current=bool(previous and previous.get('snapshot_sha256')==snapshot_sha
        and doc.revision==previous.get('receipt_revision') and inspected['ready']
        and previous['preview_sha256']==inspected['preview_sha256']
        and set(previous['critical_operand_paths'])==set(inspected['critical_operand_paths']))
    return dict(version=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,project_id=doc.id,revision=doc.revision,questions=questions,
        pending_questions=[q for q in questions if q['should_ask']],history=history,
        operand_transfer=transfer,input_review=dict(current=acceptance_current,receipt=previous,
            snapshot_sha256=snapshot_sha,accepted_scope='building_inputs_only',
            normative_engine_accepted=False,complete_unsigned_penb=False),
        can_issue=False)


def record(doc, request):
    if doc.revision!=request.revision:
        raise ValueError('Konflikt revizí dotazů PENB; načtěte aktuální revizi.')
    report=state(doc); active={q['question_id']:q for q in report['questions']}
    ledger=_ledger(doc)
    if len(ledger['events'])+len(request.events)>2000:
        raise ValueError('Evidence dotazů dosáhla limitu; historii nelze tiše zahodit.')
    if len({e.question_id for e in request.events})!=len(request.events):
        raise ValueError('Jedna žádost nesmí přepsat stejný dotaz více událostmi.')
    for event in request.events:
        question=active.get(event.question_id)
        if not question or question['context_sha256']!=event.context_sha256:
            raise ValueError('Dotaz nebo jeho zdrojový kontext již není aktuální.')
        if event.status=='asked' and not question['should_ask']:
            raise ValueError('Tento nezměněný dotaz již byl položen nebo zodpovězen; nepokládejte jej znovu.')
        penb.verify_refs(doc,event.source_refs)
        assets={e['id']:e.get('sha256') for e in doc.evidence}
        ledger['events'].append(dict(**event.model_dump(mode='json'),id=str(uuid4()),
            created=store.now(),recorded_revision=doc.revision,group=question['group'],path=question['path'],
            question=question['question'],kind=question['kind'],
            source_hashes={r.asset_id:assets[r.asset_id] for r in event.source_refs}))
    draft=doc.model_copy(deep=True);draft.penb=copy.deepcopy(doc.penb or {})
    draft.penb['question_ledger']=Ledger.model_validate(ledger).model_dump(mode='json')
    return draft


def acceptance_preview(doc, workflow=None):
    workflow=_workflow(doc,workflow);report=state(doc,workflow)
    return _acceptance_payload(doc,workflow,report['operand_transfer'],report['questions'],
        report['input_review']['snapshot_sha256'])


def accept(doc, request):
    if doc.revision!=request.revision:
        raise ValueError('Konflikt revizí přijetí vstupů PENB.')
    preview=acceptance_preview(doc)
    if preview['preview_sha256']!=request.preview_sha256:
        raise ValueError('Náhled přijetí vstupů nebo jejich otisky se změnily.')
    if not preview['ready']:
        raise ValueError('Nelze přijmout neúplné vstupy nebo neověřený přenos operandů.')
    if len(request.critical_operand_paths)!=len(set(request.critical_operand_paths)) or set(request.critical_operand_paths)!=set(preview['critical_operand_paths']):
        raise ValueError('Přijetí musí výslovně potvrdit přesný seznam všech kritických přenesených operandů.')
    ledger=_ledger(doc)
    if len(ledger['acceptances'])>=1000:
        raise ValueError('Evidence přijetí dosáhla limitu; historii nelze tiše zahodit.')
    ledger['acceptances'].append(dict(id=str(uuid4()),accepted_at=store.now(),
        accepted_input_revision=doc.revision,receipt_revision=doc.revision+1,
        snapshot_sha256=preview['snapshot_sha256'],preview_sha256=preview['preview_sha256'],
        critical_operand_paths=preview['critical_operand_paths'],reviewer_role=request.reviewer_role,
        note=request.note,scope='building_inputs_only',normative_engine_accepted=False))
    draft=doc.model_copy(deep=True);draft.penb=copy.deepcopy(doc.penb or {})
    draft.penb['question_ledger']=Ledger.model_validate(ledger).model_dump(mode='json')
    return draft
