"""Private portable H native witness, reviewed in an isolated local process.

Fixed native checkpoint types only; no pickle, dynamic module, external call,
credential copy or API-process DATA switch. A digest is transport integrity,
never saved approval: every use runs current source/physical/cash review.
"""
import base64,gzip,hashlib,io,json,os,subprocess,sys,tempfile
from pathlib import Path

from . import penb_pipeline_checkpoint as codec,penb_pipeline_sources as sources

VERSION='private-source-H-native-witness-v1'
MAX_COMPRESSED=256*1024*1024
MAX_DECOMPRESSED=768*1024*1024
MAX_SOURCES=250*1024*1024
MAX_FILES=512
# Conservative pre-year protocol bound, not a measured PV time or norm.
# R11's separate existing-method before review took64.3s; two H2 side reviews
# plus source/main document rows need reserve. No numerical tolerance changes.
CHILD_TIMEOUT_SECONDS=600


def _json(value):return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()


def _loads(raw):return json.loads(raw,parse_constant=codec._bad_constant,parse_float=codec._finite_float)


def _hash(raw):return hashlib.sha256(raw).hexdigest()


def _guard_encoded(value,depth=0,budget=None):
    if budget is None:budget=[8000000]
    budget[0]-=1
    if depth>80 or budget[0]<0:raise ValueError('Native witness exceeds bounded JSON depth/item count.')
    if isinstance(value,dict):
        if any(type(k)is not str for k in value):raise ValueError('Native witness keys must be strings.')
        if value.get(codec.TAG)in('ndarray','numpy_scalar'):
            shape=value.get('shape')
            if not isinstance(shape,list)or len(shape)>8 or any(type(n)is not int or n<0 or n>50000000 for n in shape):raise ValueError('Native array has invalid dimensions.')
            size=1
            for n in shape:size*=n
            if size>50000000:raise ValueError('Native array exceeds the witness dimension bound.')
        for v in value.values():_guard_encoded(v,depth+1,budget)
    elif isinstance(value,list):
        for v in value:_guard_encoded(v,depth+1,budget)
    elif isinstance(value,str):
        if len(value)>400*1024*1024:raise ValueError('Native witness string exceeds size bound.')
    elif value is not None and type(value)not in(bool,int,float):raise ValueError('Unsupported native witness value.')


def _source_bytes(bundle):
    if set(bundle)!={'index','files_base64'}:raise ValueError('Invalid private source-bundle fields.')
    index=bundle['index'];encoded=bundle['files_base64']
    if index.get('version')!='private-registered-building-sources-1' or not isinstance(encoded,dict):raise ValueError('Invalid private original-source inventory.')
    rows=index.get('files')
    if not isinstance(rows,list)or len(rows)>MAX_FILES:raise ValueError('Too many private original source files.')
    expected=[];total=0;result={};seen=set()
    for row in rows:
        for key in('project_id','asset_id','filename','archive_member'):sources._name(row[key])
        name=row['archive_member'];identity=(row['project_id'],row['asset_id'],row['filename'])
        if name in expected or identity in seen:raise ValueError('Duplicate private source member/owner.')
        expected.append(name);seen.add(identity)
        if type(row.get('bytes'))is not int or row['bytes']<0:raise ValueError('Invalid source byte count.')
        total+=row['bytes']
        if total>MAX_SOURCES:raise ValueError('Private originals exceed the source byte bound.')
        if name not in encoded or type(encoded[name])is not str:raise ValueError('Missing original source bytes.')
        raw=base64.b64decode(encoded[name],validate=True)
        if len(raw)!=row['bytes']or _hash(raw)!=row.get('sha256'):raise ValueError('Original source bytes differ from the witness inventory.')
        result[name]=raw
    if set(encoded)!=set(expected)or index.get('bytes')!=total:raise ValueError('Extra/missing private source member or total byte count.')
    if index.get('external_norm_library_included')is not False or index.get('credentials_included')is not False:
        raise ValueError('Only registered private building originals may enter this local witness.')
    return result


def make(payload,document):
    from . import penb_pipeline
    with tempfile.TemporaryDirectory(prefix='penb-H-originals-capture-')as temporary:
        root=Path(temporary);index=sources.export([document],root)
        bundle=dict(index=index,files_base64={row['archive_member']:base64.b64encode((root/row['archive_member']).read_bytes()).decode()for row in index['files']})
    _source_bytes(bundle)
    encoded=codec._encode(payload);_guard_encoded(encoded)
    envelope=dict(version=VERSION,implementation=penb_pipeline.implementation(),native_payload=encoded,sources=bundle,
        method_approval_cached=False,can_issue=False)
    raw=_json(envelope)
    if len(raw)>MAX_DECOMPRESSED:raise ValueError('Native H witness exceeds uncompressed size limit.')
    compressed=gzip.compress(raw,mtime=0)
    if len(compressed)>MAX_COMPRESSED:raise ValueError('Native H witness exceeds compressed size limit.')
    return dict(version=VERSION,encoding='gzip_base64_fixed_native_checkpoint',sha256=_hash(compressed),bytes=len(compressed),
        decompressed_bytes=len(raw),implementation_sha256=envelope['implementation']['sha256'],payload_base64=base64.b64encode(compressed).decode(),
        method_approval_cached=False,can_issue=False)


def _unpack(witness):
    from . import penb_pipeline
    expected={'version','encoding','sha256','bytes','decompressed_bytes','implementation_sha256','payload_base64','method_approval_cached','can_issue'}
    if not isinstance(witness,dict)or set(witness)!=expected or witness['version']!=VERSION or witness['encoding']!='gzip_base64_fixed_native_checkpoint':raise ValueError('Invalid portable H witness fields/version.')
    if witness['method_approval_cached']is not False or witness['can_issue']is not False:raise ValueError('A native witness cannot carry approval/issuance.')
    if type(witness['bytes'])is not int or not 0<witness['bytes']<=MAX_COMPRESSED or type(witness['decompressed_bytes'])is not int or not 0<witness['decompressed_bytes']<=MAX_DECOMPRESSED:
        raise ValueError('Portable H witness size exceeds bounds.')
    if type(witness['payload_base64'])is not str or len(witness['payload_base64'])>4*((MAX_COMPRESSED+2)//3):raise ValueError('Portable H witness encoded size exceeds bounds.')
    compressed=base64.b64decode(witness['payload_base64'],validate=True)
    if len(compressed)!=witness['bytes']or _hash(compressed)!=witness['sha256']:raise ValueError('Portable H witness bytes changed.')
    with gzip.GzipFile(fileobj=io.BytesIO(compressed))as stream:raw=stream.read(MAX_DECOMPRESSED+1)
    if len(raw)>MAX_DECOMPRESSED or len(raw)!=witness['decompressed_bytes']:raise ValueError('Portable H witness decompression exceeds or differs from its bound.')
    envelope=_loads(raw)
    if set(envelope)!={'version','implementation','native_payload','sources','method_approval_cached','can_issue'} or envelope['version']!=VERSION:
        raise ValueError('Invalid native H envelope.')
    current=penb_pipeline.implementation()
    if envelope['implementation']!=current or witness['implementation_sha256']!=current['sha256']:
        raise ValueError('Portable H witness requires the exact original current backend/runtime.')
    if envelope['method_approval_cached']is not False or envelope['can_issue']is not False:raise ValueError('Native H envelope cannot approve a method.')
    _guard_encoded(envelope['native_payload']);_source_bytes(envelope['sources'])
    return envelope


def decode_current(witness):return codec._decode(_unpack(witness)['native_payload'])


def review_isolated(witness,result,configuration):
    """Fresh standalone document review, never mutating the API's store."""
    envelope=_unpack(witness)
    minimal=dict(cases=result.get('cases')or{})
    if 'pipeline_request'in result:minimal['pipeline_request']=result['pipeline_request']
    request=dict(witness=witness,result=codec._encode(minimal),configuration=codec._encode(configuration))
    _guard_encoded(request)
    runtime=Path(__file__).resolve().parents[1]
    code='import sys;sys.path.insert(0,sys.argv[1]);from backend.penb_h_study_transport import child;child(sys.argv[2],sys.argv[3])'
    with tempfile.TemporaryDirectory(prefix='penb-H-portable-review-')as temporary:
        folder=Path(temporary);source=folder/'request.json';out=folder/'review.json';source.write_bytes(_json(request))
        env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1')
        # The thread settings participate in implementation identity. Match
        # the already-validated parent's settings, including unset values.
        for key,value in envelope['implementation']['runtime']['blas_threads'].items():
            if value is None:
                env.pop(key,None)
            else:
                env[key]=value
        try:
            completed=subprocess.run([sys.executable,'-c',code,str(runtime),str(source),str(out)],cwd=runtime,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=CHILD_TIMEOUT_SECONDS,check=False)
        except subprocess.TimeoutExpired as error:
            raise ValueError('Isolated H reporting review exceeded the predeclared '+str(CHILD_TIMEOUT_SECONDS)+'s protocol bound; raw native checkpoints and source bytes remain preserved, no annual recomputation or approval was requested.') from error
        if completed.returncode!=0 or not out.is_file():
            reason=out.read_text()if out.is_file()else completed.stderr.decode(errors='replace')[-4000:]
            raise ValueError('Isolated H native review failed: '+reason)
        report=_loads(out.read_bytes())
        from .penb_h_study_document import METHOD
        if not isinstance(report,dict)or report.get('method')!=METHOD:raise ValueError('Unexpected isolated H reviewer output.')
        return report


def _review_without_annual_solver(payload,result,configuration):
    from . import epb_building,epb_research,penb_hourly,penb_pipeline_calculation,penb_h_study_document
    annual_codes={module.calculate.__code__ for module in
        (epb_building,epb_research,penb_hourly,penb_pipeline_calculation)}

    def guard_annual_call(frame,event,arg):
        if event=='call' and frame.f_code in annual_codes:
            raise RuntimeError('An isolated H witness reviewer cannot run an annual solver.')

    # Acceptance inspects the original solver callable's source.
    # Block execution without replacing the callable under review.
    previous_profile=sys.getprofile()
    sys.setprofile(guard_annual_call)
    try:
        return penb_h_study_document._review_loaded(payload,result,configuration)
    finally:
        sys.setprofile(previous_profile)


def child(request_path,result_path):
    """Fixed local subprocess entry; no arbitrary module, callback or pickle."""
    destination=Path(result_path)
    try:
        raw=Path(request_path).read_bytes()
        if len(raw)>2*MAX_DECOMPRESSED:raise ValueError('Isolated H request exceeds size limit.')
        request=_loads(raw)
        if set(request)!={'witness','result','configuration'}:raise ValueError('Unexpected isolated H request fields.')
        envelope=_unpack(request['witness']);payload=codec._decode(envelope['native_payload'])
        _guard_encoded(request['result']);_guard_encoded(request['configuration'])
        result=codec._decode(request['result']);configuration=codec._decode(request['configuration'])
        from .models import Document
        from .penb_assessment_models import Assessment
        if type(payload.get('document'))is not Document or type(configuration)is not Assessment:raise ValueError('Native H document/configuration has an unexpected fixed type.')
        files=_source_bytes(envelope['sources'])
        # This is a dedicated subprocess. The CLI-only restore helper cannot
        # alter the parent API process's store or ongoing project jobs.
        with sources.restore(envelope['sources']['index'],files):
            from . import store
            store.init();document=payload['document'];native=document.model_dump_json()
            with store.connect()as connection:connection.execute('INSERT INTO projects(id,document) VALUES(?,?)',(document.id,native))
            # A reviewer may reconstruct all8760 system books, but must never
            # invoke an annual building PDE or schedule/run another year.
            reviewed=_review_without_annual_solver(payload,result,configuration)
        destination.write_bytes(_json(reviewed))
    except Exception as error:
        destination.write_bytes(_json(dict(error_type=type(error).__name__,reason=str(error),method_approval_granted=False,can_issue=False)))
        raise
