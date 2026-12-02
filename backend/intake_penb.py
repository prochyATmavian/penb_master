"""The wizard's single readiness check before starting the real PENB pipeline."""
from pydantic import Field, ValidationError

from . import penb, penb_pipeline, penb_workflow, source_data
from .models import Model


class GenerateRequest(Model):
    revision: int = Field(strict=True, ge=0)
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


def pipeline_request(doc):
    purpose = penb.current_inputs(doc).get('purpose', {}).get('value') or {}
    payload = purpose.get('pipeline_request')
    if payload is None and purpose.get('legal_scope_preparation'):
        payload = {'legal_scope': purpose['legal_scope_preparation']}
    if payload is None:
        return None
    if not isinstance(payload, dict) or 'revision' in payload:
        raise ValueError('Uložené zadání PENB musí být objekt bez čísla revize.')
    return penb_pipeline.Request.model_validate(dict(payload, revision=doc.revision))


def inspect(doc, audit, handoff_blockers):
    result = dict(status='audit_pending', ready=False, preview_sha256=None, groups=[], blockers=[],
                  missing_count=0)
    if not audit['complete']:
        return result
    rows = {}
    blockers = result['blockers']

    def field(group, path, reason):
        rows.setdefault(group, {})[path] = {'path': path, 'reason': reason}

    def block(code, reason, route='technical'):
        if not any(entry['id'] == code and entry['reason'] == reason for entry in blockers):
            blockers.append(dict(id=code, route=route, reason=reason))

    for reason in handoff_blockers:
        block('building_preparation', reason)

    workflow = None
    preview = None
    try:
        workflow = penb_workflow.report(doc, include_question_lifecycle=False)
        request = pipeline_request(doc)
        if request is None:
            block('legal_scope_missing', 'Připravit zdrojově doložený účel, rozhodné datum a rozsah výpočtu PENB.')
        else:
            preview = penb_pipeline.preview(doc, request, evidence_workflow=workflow)
            workflow = preview.get('evidence_workflow') or workflow
            for item in preview['blockers']:
                route = 'application' if item['scope']=='engine' or item['id']=='legal_version_review_required' else 'technical'
                block(item['id'], item['reason'], route)
            if preview['ready_to_calculate'] and not preview['document_questions'] and not handoff_blockers:
                transfer = workflow.get('source_data_review') or source_data.assess(doc)
                for item in transfer['issues']:
                    block(item['code'], item['message'])
                if transfer['ready']:
                    result['preview_sha256'] = preview['preview_sha256']
                    result['ready'] = True
    except ValidationError:
        block('pipeline_request_invalid', 'Opravit strukturu uloženého výpočtového zadání PENB.')
    except ValueError as error:
        block('preflight_unavailable', str(error), 'application')

    if workflow:
        inputs = workflow['building_inputs']
        for item in inputs['missing_parameters'] + inputs['conflicts']:
            field(item['group'], item['path'], item['reason'])
        for item in inputs['blockers']:
            code = item['code']
            group = code.removeprefix('input.')
            if group in penb.INDEX and not rows.get(group):
                field(group, code, item['next_action'])
            elif group not in penb.INDEX:
                block(code, item['detail'])
        for item in workflow['engine']['unsupported_inputs']:
            block('unsupported_method', item['reason'], 'application')
    if preview:
        by_path = {path for group in rows.values() for path in group}
        for item in preview['questions'] + preview['document_questions']:
            path = item['path']
            if path not in by_path:
                head = path.split('.', 1)[0]
                group = 'purpose' if head == 'legal_scope' else penb_workflow.OWNERS.get(head, 'identity')
                field(group, path, item['question'])

    result['groups'] = [dict(id=group, label=penb.INDEX[group][1] if group in penb.INDEX else group,
                             items=list(items.values())) for group, items in rows.items()]
    result['missing_count'] = sum(len(group['items']) for group in result['groups'])
    result['status'] = 'ready' if result['ready'] else 'needs_preparation'
    return result
