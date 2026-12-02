"""MCP App: existing local wizard with user-initiated messages to its owning chat."""
from pathlib import Path
from urllib.parse import urlparse
from typing import Literal

URI='ui://rebuild/intake-panel-v1.html'

def register(mcp,call,api):
    origin=urlparse(api)
    if origin.scheme!='http' or origin.hostname not in ('127.0.0.1','localhost','::1') or origin.username or origin.password or origin.path or origin.query or origin.fragment:
        raise ValueError('Panel RE:BUILD vyžaduje místní API.')

    @mcp.resource(URI,mime_type='text/html;profile=mcp-app',meta={
        'ui':{'csp':{'frameDomains':[api],'connectDomains':[],'resourceDomains':[]}},
        'openai/ui':{'availableDisplayModes':['fullscreen'],'preferredDisplayMode':'fullscreen'}})
    def intake_panel_html():
        import json
        html=(Path(__file__).parent/'ui/intake-panel.html').read_text()
        script=(Path(__file__).parent/'ui/intake-panel.js').read_text()
        return html.replace('/*REBUILD_ORIGIN*/',json.dumps(api)).replace('/*REBUILD_PANEL_SCRIPT*/',script)

    @mcp.tool(title='RE:BUILD',meta={'ui':{'resourceUri':URI},'openai/ui':{'entrypoints':[{'type':'thread'}]}})
    def open_rebuild_panel(project_id:str|None=None)->dict:
        """Open the RE:BUILD wizard as a panel in THIS chat. Its Process buttons send a user message to this chat; never launch a hidden CLI agent. Opening the panel alone does not start analysis."""
        projects=call('/projects')
        if project_id is None:project_id=projects[-1]['id'] if projects else None
        if project_id and not any(p['id']==project_id for p in projects):raise ValueError('Projekt neexistuje.')
        return dict(project_id=project_id,origin=api,execution='chat',analysis_started=False)

    @mcp.tool(meta={'ui':{'visibility':['app']}})
    def prepare_intake_chat_run(project_id:str,expected_revision:int,stage:Literal['analysis','building','model','materials','zones','systems','actual','penb'],request_id:str)->dict:
        """UI-only: register ONE explicit Process click. Returns a queued job and scoped prompt for ui/message to the owning chat. Does not start a background process or claim AI is running."""
        job=call(f'/projects/{project_id}/intake-flow/run','POST',dict(revision=expected_revision,stage=stage,execution='chat',request_id=request_id))
        from_prompt=(f"V panelu RE:BUILD spouštím krok {stage} pro budovu {project_id}. Proveď jej v tomto chatu. "
            f"Nejprve přejmi úlohu nástrojem update_intake_chat_run s project_id={project_id}, job_id={job['id']}, "
            f"request_id={job['claim_token']}, action=claim. Řiď se vráceným zadáním. "
            "Ukládej výstupy vymezené v zadání. Před další dávkou ověř get_job a respektuj zastavení. "
            "Na konci stejným nástrojem ulož action=complete se shrnutím, při chybě action=failed. Nepotvrzuj lidská schválení.")
        return dict(job=job,prompt=from_prompt)

    @mcp.tool()
    def update_intake_chat_run(project_id:str,job_id:str,request_id:str,action:Literal['claim','progress','complete','failed','delivery_failed'],message:str='')->dict:
        """Claim a user-clicked RE:BUILD panel job in this chat, save progress, or finish. Claim returns the full scoped task. Before each batch check get_job for cancellation. Complete is accepted only after the backend verifies the actual current audit/model/PENB; a text summary cannot substitute for saved work. Never claim without a matching UI request."""
        return call(f'/projects/{project_id}/intake-flow/jobs/{job_id}/chat','POST',dict(request_id=request_id,action=action,message=message))
