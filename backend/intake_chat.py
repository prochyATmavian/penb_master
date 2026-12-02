"""Explicit UI requests handled in the chat owning the MCP App panel."""
import secrets
from typing import Literal
from pydantic import Field
from . import store,intake_agent,intake_audit,intake_flow,intake_questions
from .models import Model

class Update(Model):
    request_id:str
    action:Literal['claim','progress','complete','failed','delivery_failed']
    message:str=Field(default='',max_length=2000)

def start(doc,body,api):
    if not body.request_id or len(body.request_id)>100:raise ValueError('Chybí identifikátor kliknutí v panelu.')
    with intake_agent._lock:
        jobs=store.jobs(doc.id)
        previous=next((j for j in jobs if j.get('execution')=='chat' and j.get('request_id')==body.request_id),None)
        if previous:
            if previous['stage']!=body.stage:raise ValueError('Stejné kliknutí nelze použít pro jiný krok.')
            return previous
        if body.revision!=doc.revision:raise ValueError('Konflikt revizí: obnovte podklady.')
        if not doc.evidence:raise ValueError('Nejprve nahrajte podklady budovy.')
        if any(j['status'] in ('queued','running') for j in jobs):raise ValueError('V projektu již probíhá úloha.')
        if body.stage not in ('analysis','actual','penb') and (not intake_audit.state(doc)['complete'] or intake_questions.pending_entries(doc)):raise ValueError('Nejprve dokončete úplný rozbor podkladů.')
        if body.stage in ('materials','zones','systems') and not ((doc.building or {}).get('parts') or doc.rooms):raise ValueError('Nejprve vytvořte pracovní 3D model.')
        if body.stage=='penb':intake_agent.require_penb_preparation(doc)
        metadata={}
        if body.stage=='analysis':
            doc,metadata=intake_agent.prepare_analysis(doc)
        elif body.stage=='actual':
            metadata=intake_agent.prepare_actual(doc)
        job=store.new_job(doc.id,'intake-agent',doc.revision)
        job.update(stage=body.stage,execution='chat',api=api,request_id=body.request_id,
            claim_token=secrets.token_urlsafe(24),progress='Čeká na přijetí úkolu v tomto chatu.',
            authorization=dict(action='user-started-building-intake',source='mcp-app-user-click',data_destination='OpenAI',project_id=doc.id,stage=body.stage))
        job.update(metadata)
        store.put_job(job)
        return job

def update(project_id,job_id,body):
    with intake_agent._lock:
        job=store.get_job(job_id)
        if job['project_id']!=project_id or job.get('execution')!='chat':raise ValueError('Úloha nepatří tomuto panelu.')
        if not secrets.compare_digest(job.get('claim_token',''),body.request_id):raise ValueError('Neplatný identifikátor předání do chatu.')
        if job.get('cancel_requested') or job['status'] in ('cancelled','interrupted'):raise ValueError('Úloha byla zastavena. Nepokračujte v jejím zpracování.')
        if body.action=='claim':
            if job['status']!='queued':raise ValueError('Úloha již byla přijata nebo ukončena.')
            job.update(status='running',progress='AI v tomto chatu převzala zpracování podkladů.',claimed_at=store.now())
        elif body.action=='delivery_failed':
            if job['status']!='queued':raise ValueError('Převzatou úlohu nelze označit jako nedoručenou.')
            job.update(status='failed',error=body.message or 'Úkol se nepodařilo předat do chatu.',progress='Předání do chatu se nezdařilo.')
        else:
            if job['status']!='running':raise ValueError('Nejprve musí AI převzít čekající úlohu.')
            if body.action=='complete':intake_agent.finalize_job(job,body.message)
            elif body.action=='failed':job.update(status='failed',error=body.message or 'Zpracování se nedokončilo.',progress='AI potřebuje další kontrolu.')
            else:job.update(progress=body.message or job['progress'],last_activity_at=store.now())
        store.put_job(job)
    result={'job':job}
    if body.action=='claim':
        doc=store.get(project_id)
        text=intake_agent.prompt(doc,job['stage'],supplement=job.get('analysis_scope')=='supplement',job_id=job['id'])
        text=text.replace('Používej pouze omezené MCP funkce rebuild_intake.','Používej MCP funkce RE:BUILD dostupné v tomto chatu.')
        result['instructions']=text
    return result
