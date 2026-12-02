"""Only one intake project; source transcription and model creation stay scoped."""
import functools,inspect,os
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
import mcp_server as bridge
PROJECT=os.environ['REBUILD_INTAKE_PROJECT'];STAGE=os.environ['REBUILD_INTAKE_STAGE'];original_call=bridge.call

def scoped_call(path,method='GET',body=None):
    schemas=('/reconstruction/schema','/drawing-workspace/schema','/penb/schema','/penb/workflow-schema','/penb/pipeline/schema','/penb/requirements','/penb/normative','/penb/compliance')
    if path in schemas and method=='GET':return original_call(path,method,body)
    if path.startswith('/jobs/') and method=='GET':
        job=original_call(path,method,body)
        if job.get('project_id')!=PROJECT:raise ValueError('Úloha nepatří tomuto projektu.')
        return job
    if not path.startswith('/projects/'+PROJECT+'/') and path!='/projects/'+PROJECT:raise ValueError('Jiný projekt není součástí příjmu.')
    if any(x in path for x in ('/reviews','/approve','/simulate','/visits','/references')):raise ValueError('Lidské kontroly, měření a výpočty nejsou oprávněním tohoto běhu.')
    if '/penb' in path and (STAGE not in ('building','penb') or path.endswith('/run')):
        raise ValueError('Výpočet spouští uživatel v závěrečném kroku PENB.')
    return original_call(path,method,body)

bridge.call=scoped_call
TOOLS=['get_photo_evidence','record_photo_annotation','get_project','read_evidence','read_evidence_text','get_intake_flow','get_intake_audit','record_intake_audit','finish_intake_audit','record_intake_gap','get_drawing_workspace_schema','get_drawing_workspace','edit_drawing_workspace','get_source_data','record_source_data','get_document_building_schema','get_document_model_audit','get_document_plan_comparison','get_document_quality_gate','get_data_collection','get_job']
TOOLS+=['get_intake_contract','get_penb_requirements','get_penb_normative_capabilities','get_penb_compliance_register']
TOOLS+=['get_intake_questions','get_intake_prepared_regions','record_intake_prepared_regions']
if STAGE=='analysis':TOOLS+=['analyze_ifc_model']
if STAGE=='analysis':TOOLS=[name for name in TOOLS if name not in ('edit_drawing_workspace','get_drawing_workspace_schema','get_document_building_schema')]
if STAGE in ('model','building'):TOOLS+=['preview_document_building','apply_document_building','get_building_completion','preview_building_completion','apply_building_completion','save_building_recipe','preview_drawing_workspace_opening','apply_drawing_workspace_opening','apply_ifc_storey']
if STAGE in ('materials','building'):TOOLS+=['preview_data_collection','apply_data_collection','get_construction_inputs','preview_construction_inputs','apply_construction_inputs']
if STAGE in ('zones','building'):TOOLS+=['get_thermal_zoning','preview_thermal_zoning','apply_thermal_zoning','get_zone_thermal_conditions','set_zone_thermal_conditions','preview_thermal_zone_merge','merge_thermal_zones']
if STAGE=='actual':
    TOOLS=[name for name in TOOLS if name.startswith('get_') or name.startswith('read_')]
    TOOLS+=['get_actual_state','record_actual_state','get_document_openings','preview_document_opening_repair','apply_document_opening_repair',
            'get_building_completion','save_building_recipe','preview_building_completion','apply_building_completion',
            'preview_data_collection','apply_data_collection']
if STAGE=='penb':
    TOOLS.remove('edit_drawing_workspace')
    TOOLS+=['get_document_openings',
            'get_thermal_zoning','preview_thermal_zoning','apply_thermal_zoning','get_zone_thermal_conditions','set_zone_thermal_conditions',
            'get_construction_inputs','preview_construction_inputs','apply_construction_inputs','preview_data_collection','apply_data_collection']
if STAGE in ('building','penb'):
    TOOLS+=['get_actual_state','get_intake_questions','get_intake_handoff',
            'get_penb_schema','get_penb_workflow_schema','get_penb_pipeline_schema','get_penb_workflow','get_penb_pipeline',
            'record_penb_inputs','preview_penb_pipeline']

def scoped(fn):
    sig=inspect.signature(fn)
    @functools.wraps(fn)
    def wrapped(*args,**kwargs):
        values=sig.bind(*args,**kwargs).arguments
        if values.get('project_id',PROJECT)!=PROJECT:raise ValueError('Jiný projekt není součástí příjmu.')
        if STAGE=='analysis' and fn.__name__=='record_source_data' and any(
                f.get('property')=='source_2d_trace' and f.get('disposition','use')!='exclude' for f in values.get('facts',[])):
            raise ValueError('První rozbor ukládá údaje ze zdrojů; geometrické trasy patří až do přípravy modelu.')
        if fn.__name__=='edit_drawing_workspace' and values.get('operation')=='set_link' and (values.get('payload') or {}).get('link',{}).get('status')=='confirmed':
            raise ValueError('AI navrhne vazbu k přezkumu, nepotvrzuje lidskou kontrolu.')
        if fn.__name__ in ('preview_data_collection','apply_data_collection') and values.get('operation') not in ('prepare','upsert_type','split_type','merge_types','upsert_observation'):
            raise ValueError('AI přiřazuje doložené materiály; návštěvy a odborné přijetí zůstávají člověku.')
        result=fn(*args,**kwargs)
        if fn.__name__=='record_source_data':
            return {k:result[k] for k in ('project_id','revision','counts','page_counts','semantic_extraction_certified') if k in result}
        if fn.__name__=='record_intake_gap':
            return dict(project_id=result['id'],revision=result['revision'],gap_id=values['gap']['id'],saved=True)
        return result
    return wrapped

mcp=FastMCP('rebuild_intake')
for name in dict.fromkeys(TOOLS):
    read=name.startswith(('get_','preview_')) or name=='read_evidence'
    mcp.tool(name=name,annotations=ToolAnnotations(readOnlyHint=read,destructiveHint=not read,idempotentHint=read,openWorldHint=False))(scoped(getattr(bridge,name)))
if __name__=='__main__':mcp.run()
