"""Scoped tools for a user-started annotation repair, sharing the real app API."""
import functools
import inspect
import os
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
import mcp_server as bridge

PROJECT=os.environ['REBUILD_FEEDBACK_PROJECT']
FEEDBACK=os.environ['REBUILD_FEEDBACK_ID']
api_call=bridge.call


def scoped_call(path,method='GET',body=None):
    if path=='/reconstruction/schema' and method=='GET':return api_call(path,method,body)
    if not path.startswith(f'/projects/{PROJECT}/') and path!=f'/projects/{PROJECT}':
        raise ValueError('Oprava je omezená na vybraný projekt.')
    if '/model-feedback/' in path and not path.startswith(f'/projects/{PROJECT}/model-feedback/{FEEDBACK}/'):
        raise ValueError('Oprava je omezená na vybranou připomínku.')
    return api_call(path,method,body)


bridge.call=scoped_call
mcp=FastMCP('rebuild_feedback')
TOOLS=['get_project','get_model_feedback','review_model_feedback','read_evidence',
       'get_scan_assembly','get_scan_openings','fit_scan_openings','preview_scan_assembly','apply_scan_assembly',
       'get_scan_thermal_schema','preview_scan_thermal_model','apply_scan_thermal_model',
       'analyze_scan_stairs','get_scan_stair_schema','preview_scan_stairs','apply_scan_stairs',
       'get_building_fusion','get_building_fusion_schema','preview_building_fusion','apply_building_fusion',
       'get_document_building_schema','preview_document_building','apply_document_building',
       'get_building_completion','preview_building_completion','apply_building_completion','save_building_recipe',
       'get_reconstruction_report','record_reconstruction_review','get_source_coverage','get_environment_assessment']


def scoped(fn):
    sig=inspect.signature(fn)
    @functools.wraps(fn)
    def wrapped(*args,**kwargs):
        values=sig.bind(*args,**kwargs).arguments
        if values.get('project_id',PROJECT)!=PROJECT:raise ValueError('Jiný projekt není součástí opravy.')
        if values.get('feedback_id',FEEDBACK)!=FEEDBACK:raise ValueError('Jiná připomínka není součástí opravy.')
        return fn(*args,**kwargs)
    return wrapped


if os.environ.get('REBUILD_FEEDBACK_PREFLIGHT')=='schema-only':TOOLS=['get_document_building_schema']

for name in TOOLS:
    read_only=name.startswith(('get_','preview_','fit_','analyze_')) or name=='read_evidence'
    mcp.tool(name=name,annotations=ToolAnnotations(readOnlyHint=read_only,destructiveHint=not read_only,
                                                 idempotentHint=read_only,openWorldHint=False))(scoped(getattr(bridge,name)))

if __name__=='__main__':mcp.run()
