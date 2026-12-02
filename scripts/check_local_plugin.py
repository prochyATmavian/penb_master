"""Verify the prepared plugin's manifests, archive, runtime and real stdio tools."""
import argparse,asyncio,hashlib,json,zipfile
from pathlib import Path
import jsonschema,yaml
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'integrations/plugins/rebuild-assistant'


def validate_package():
    portable=json.loads((PLUGIN/'plugin.json').read_text());legacy=json.loads((PLUGIN/'.codex-plugin/plugin.json').read_text());mcp=json.loads((PLUGIN/'mcp.json').read_text())
    assert portable['name']==legacy['name']=='rebuild-assistant' and portable['version']==legacy['version']
    assert portable['extensions']['com.openai']['interface']==legacy['interface']
    assert len(legacy['interface']['shortDescription'])<=30
    for name,data in [('plugin',portable),('mcp',mcp)]:
        schema=json.loads((ROOT/f'artifacts/plugin-schemas/{name}.schema.json').read_text());jsonschema.validate(data,schema)
    skills=[]
    for p in sorted((PLUGIN/'skills').glob('*/SKILL.md')):
        text=p.read_text();assert text.startswith('---\n');front=yaml.safe_load(text.split('---',2)[1]);assert front['name']==p.parent.name and front['description'].strip();skills.append(front['name'])
        assert p.stat().st_size<1024*1024
    assert set(skills)=={'rebuild-local','reconstruct-building'}
    agent=yaml.safe_load((PLUGIN/'skills/reconstruct-building/agents/openai.yaml').read_text());assert agent['policy']['allow_implicit_invocation'] is True
    assert (PLUGIN/'assets/icon.svg').is_file()
    archive=ROOT/f"artifacts/rebuild-assistant-{portable['version']}.zip"
    with zipfile.ZipFile(archive) as z:
        names=z.namelist();assert 'plugin.json' in names and '.codex-plugin/plugin.json' in names
        assert all(not Path(n).is_absolute() and '..' not in Path(n).parts for n in names)
        assert not any(n.startswith(('data/','artifacts/','node_modules/','.venv/')) or n.lower().endswith(('.heic','.ifc','.glb','.sqlite3')) for n in names)
        manifest=json.loads(z.read('package-manifest.json'))
        assert manifest['house_data_included'] is False
        for name,digest in manifest['files'].items():assert hashlib.sha256(z.read(name)).hexdigest()==digest and z.read(name)==(PLUGIN/name).read_bytes()
        assert hashlib.sha256((ROOT/'integrations/mcp_server.py').read_bytes()).hexdigest()==manifest['source_mcp_sha256']
    return dict(package_valid=True,skills=skills,files=len(names),archive_bytes=archive.stat().st_size,house_data_included=False)


async def smoke(project,plugin_path=PLUGIN):
    params=StdioServerParameters(command='python3',args=[str(plugin_path/'scripts/launch_mcp.py')],cwd=str(plugin_path))
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize();tools=await client.list_tools();names={t.name for t in tools.tools}
            assert {'prepare_building_intake','get_reconstruction_plan','read_evidence','apply_scan_roof','apply_thermal_zoning','analyze_scan_stairs','record_building_description','get_project_weather','search_building_location','select_project_weather','get_plan_repair','preview_plan_repair','apply_plan_repair','run_model_test','get_ground_model','prepare_ground_model','get_sensitivity_analysis','configure_sensitivity_analysis','run_sensitivity_analysis','export_sensitivity_analysis',
                    'get_document_building_schema','preview_document_building','apply_document_building','get_reconstruction_report','record_reconstruction_review','export_reconstruction_report'}<=names
            contract=await client.call_tool('get_document_building_schema',{});assert not contract.isError,contract
            assert {'get_environment_assessment','record_environment_assessment'}<=names
            public_names={'get_public_building_schema','inspect_public_building_data','fit_public_roof','preview_public_building','apply_public_building','get_source_coverage','record_source_coverage'}
            assert public_names<=names
            contract=await client.call_tool('get_public_building_schema',{});assert not contract.isError,contract
            coverage_result=await client.call_tool('get_source_coverage',dict(project_id=project));assert not coverage_result.isError,coverage_result
            coverage=json.loads(next(c.text for c in coverage_result.content if c.type=='text'))
            external_response=await client.call_tool('get_environment_assessment',dict(project_id=project));assert not external_response.isError,external_response
            external=json.loads(next(c.text for c in external_response.content if c.type=='text'))
            penb_names={'prepare_penb_intake','get_penb_requirements','get_penb_schema','get_penb_assessment','record_penb_inputs','preview_penb_package','prepare_penb_package','upload_penb_artifact','record_penb_calculation','get_penb_normative_capabilities','run_penb_reference_tests','calculate_penb_monthly_zone','get_penb_compliance_register','calculate_penb_hourly_zone','calculate_penb_reference_envelope','calculate_penb_reference_primary'}
            assert penb_names<=names
            epb_names={'get_epb_research_workbench','calculate_epb_ground_slab','calculate_epb_research_zone','calculate_epb_research_building','run_epb_research'}
            assert epb_names<=names
            epb_response=await client.call_tool('get_epb_research_workbench',dict(project_id=project));assert not epb_response.isError,epb_response
            epb_state=json.loads(next(c.text for c in epb_response.content if c.type=='text'))
            assert epb_state['can_run_without_normative_intake'] and not epb_state['can_issue']
            penb_names|=epb_names
            working_names={'get_penb_working_schema','get_penb_working_calculations','preview_penb_working_calculation','run_penb_working_calculation','export_penb_replay_runtime'}
            assert working_names<=names
            working_response=await client.call_tool('get_penb_working_calculations',dict(project_id=project));assert not working_response.isError,working_response
            working_state=json.loads(next(c.text for c in working_response.content if c.type=='text'));assert working_state['project_id']==project and not working_state['can_issue']
            penb_names|=working_names
            penb_response=await client.call_tool('get_penb_assessment',dict(project_id=project));assert not penb_response.isError,penb_response
            penb_state=json.loads(next(c.text for c in penb_response.content if c.type=='text'))
            assert len(penb_state['inputs'])==20 and penb_state['can_issue'] is False
            penb_schema=await client.call_tool('get_penb_schema',{});assert not penb_schema.isError,penb_schema
            assert external['required'] and len(external['items'])==7 and 'ready_for_energy_interpretation' in external
            report=await client.call_tool('get_reconstruction_report',dict(project_id=project));assert not report.isError,report
            result=await client.call_tool('get_reconstruction_plan',dict(project_id=project));assert not result.isError,result
            parsed=json.loads(next(c.text for c in result.content if c.type=='text'));assert parsed['project_id']==project
            mandatory={s['id']:s for s in parsed['steps']}
            assert all(mandatory[name]['required'] for name in ['environment_assessment','solar_context','ground_model','weather'])
            climate=await client.call_tool('get_project_weather',dict(project_id=project));assert not climate.isError,climate
            climate_data=json.loads(next(c.text for c in climate.content if c.type=='text'))
            if parsed.get('route')=='documents':
                review_data=json.loads(next(c.text for c in report.content if c.type=='text'))
                map_tool=next(t for t in tools.tools if t.name=='preview_map_alignment')
                assert 'ground_anchor' in map_tool.inputSchema['properties']
                context_result=await client.call_tool('get_map_context',dict(project_id=project));assert not context_result.isError,context_result
                context=json.loads(next(c.text for c in context_result.content if c.type=='text'))
                map_preview=False
                if context['current']:
                    saved=context['context'];reg=saved['registration']
                    inspected=await client.call_tool('inspect_public_building_data',dict(bundle_id=saved['bundle_id'],target_id=saved['target_id']));assert not inspected.isError,inspected
                    response=await client.call_tool('preview_map_alignment',dict(project_id=project,expected_revision=parsed['revision'],bundle_id=saved['bundle_id'],target_id=saved['target_id'],front_edge=reg['front_edge'],source_points=reg['source_points'],target_points=reg['target_points_sjtsk'],ground_anchor=reg.get('ground_anchor')))
                    assert not response.isError,response
                    map_preview=True
                return dict(mcp_initialized=True,tools=len(names),penb_tools=len(penb_names),penb_status=penb_state['status'],penb_can_issue=False,plan_read=True,route='documents',document_schema_read=True,
                            environment_required=True,environment_topics=len(external['items']),environment_ready=external['ready_for_energy_interpretation'],
                            map_context_read=True,map_current=context['current'],map_preview_read=map_preview,map_ground_anchor_supported=True,
                            evidence_review_read=True,review_current=review_data['report_current'],
                            public_tools=len(public_names),public_schema_read=True,source_coverage_read=True,
                            incomplete_facades=coverage['incomplete_facades'],complete_opening_inventory=coverage['complete_opening_inventory'],
                            weather_read=True,weather_station=climate_data['station']['name'] if climate_data['station'] else None,
                            project_revision=parsed['revision'],visual_draft_ready=parsed['visual_draft_ready'],
                            energy_ready=parsed['energy_ready'],mutated_project=False)
            soil=await client.call_tool('get_ground_model',dict(project_id=project));assert not soil.isError,soil
            sensitivity=await client.call_tool('get_sensitivity_analysis',dict(project_id=project));assert not sensitivity.isError,sensitivity
            sensitivity_data=json.loads(next(c.text for c in sensitivity.content if c.type=='text'))
            repair=await client.call_tool('get_plan_repair',dict(project_id=project));assert not repair.isError,repair
            stairs=await client.call_tool('analyze_scan_stairs',dict(project_id=project));assert not stairs.isError,stairs
            stair_audit=json.loads(next(c.text for c in stairs.content if c.type=='text'))
            return dict(penb_tools=len(penb_names),penb_status=penb_state['status'],penb_can_issue=False,sensitivity_read=True,sensitivity_auto=sensitivity_data['auto'],sensitivity_parameters=len(sensitivity_data['parameters']),weather_read=True,weather_station=climate_data['station']['name'] if climate_data['station'] else None,weather_method=climate_data['method'],stair_audit_read=True,stair_detections=stair_audit['detected_count'],mcp_initialized=True,tools=len(names),plan_read=True,project_revision=parsed['revision'],visual_draft_ready=parsed['visual_draft_ready'],energy_ready=parsed['energy_ready'],mutated_project=False)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--project',required=True);p.add_argument('--plugin-path',type=Path,default=PLUGIN);args=p.parse_args()
    report={**validate_package(),**asyncio.run(smoke(args.project,args.plugin_path)), 'verified_runtime_path':str(args.plugin_path)}
    (ROOT/'artifacts/plugin-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
