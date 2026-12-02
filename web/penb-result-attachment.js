import {computed, ref, watch} from 'vue';
import {pipelinePresentation} from './penb-pipeline.js';

const indexName = 'REBUILD-energeticke-posouzeni.txt';
const transferName = 'REBUILD-overeni-mezizonoveho-prenosu.txt';
const number = new Intl.NumberFormat('cs-CZ', {maximumFractionDigits: 1});
const digest = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);

export function associatedReport(record, doc) {
  if (record?.schema !== 'rebuild.energy-assessment.v1' || record.project_id !== doc.id) return null;
  const pdf = doc.evidence.find(asset => asset.kind === 'document' &&
    asset.sha256 === record.pdf_sha256 && asset.filename.toLowerCase().endsWith('.pdf'));
  const metrics = [record.heat_kwh, record.delivered_kwh, record.primary_kwh_m2];
  if (!pdf || !/^[0-9a-f]{64}$/.test(record.pdf_sha256) ||
    !Number.isInteger(record.model_revision) || record.model_revision < 1 ||
    record.model_revision > doc.revision || !metrics.every(v => Number.isFinite(v) && v >= 0) ||
    !/^[A-G]$/.test(record.energy_class)) return null;
  return {pdf, record};
}

export function associatedTransfer(check, report) {
  if (!report || check?.schema !== 'rebuild.partition-transfer.v1' ||
      check.project_id !== report.record.project_id || check.pdf_sha256 !== report.pdf.sha256 ||
      check.model_revision !== report.record.model_revision || !Array.isArray(check.runs) ||
      check.runs.length !== 2) return null;
  const actual = check.runs.find(run => run.role === 'actual');
  const reference = check.runs.find(run => run.role === 'reference');
  if (!actual || !reference || actual.input_sha256 === reference.input_sha256 ||
      Math.abs(actual.annual_heating_kwh - report.record.heat_kwh) > 1e-5) return null;
  for (const run of [actual, reference]) {
    if (run.method !== 'd2-partition-transfer-replay-v1' || run.status !== 'verified' ||
        run.transfer_verified !== true || !digest(run.input_sha256) || !digest(run.engine_sha256) ||
        !digest(run.verifier_sha256) || !Number.isFinite(run.annual_heating_kwh) ||
        !Number.isInteger(run.partitions) || run.partitions < 1 || run.compared_hours !== 8760 ||
        run.warmup_hours !== 744 || run.side_hours !== 2 * run.partitions * run.compared_hours) return null;
    for (const key of ['surface_k', 'previous_neighbour_k', 'room_w', 'boundary_w', 'storage_w']) {
      const error = run.maximum_errors?.[key];
      if (!Number.isFinite(error) || error < 0 || error > (key.endsWith('_k') ? 1e-6 : 1e-5)) return null;
    }
  }
  return {actual, reference};
}

export const PenbResultAttachment = {
  props: ['doc', 'jobs'],
  setup(props) {
    const report = ref(null), error = ref('');
    const native = ref(null);
    const currentRun = computed(() => props.jobs?.find(job => job.kind === 'penb-pipeline'
      && job.project_id === props.doc.id && job.revision === props.doc.revision && job.status === 'complete'));
    watch(() => [props.doc.id, props.doc.revision, currentRun.value?.id], async ([id, revision, jobId], _, onCleanup) => {
      native.value = null;
      if (!jobId) return;
      // The worker records this state only after publishing the PDF and its manifest.
      // Loading the full input review here can take minutes for a multizone model.
      if (currentRun.value.progress === 'PENB · incomplete_working_draft') {
        native.value = {
          url: '/api/projects/' + encodeURIComponent(id) + '/penb/pipeline/files/' + encodeURIComponent(jobId) + '/penb.pdf',
          complete: false,
          revision,
        };
        return;
      }
      const controller = new AbortController();
      onCleanup(() => controller.abort());
      try {
        const response = await fetch('/api/projects/' + id + '/penb/pipeline', {signal: controller.signal});
        if (!response.ok) return;
        const state = await response.json();
        const run = state.runs?.find(item => item.id === jobId);
        if (!run || controller.signal.aborted) return;
        const view = pipelinePresentation({runs: [run]}, {id, revision});
        const pdf = view.links.find(link => link.key === 'penb.pdf');
        if (view.current && pdf) native.value = {url: pdf.url, complete: view.complete && view.result.implementation_current, revision};
      } catch {
        // The independently archived PDF remains accessible if the result cannot be fetched.
      }
    }, {immediate: true});
    const index = computed(() => [...(props.doc.evidence || [])].reverse()
      .find(asset => asset.kind === 'document' && asset.filename === indexName));
    watch(() => [props.doc.id, index.value?.id], async ([id, key], previous, onCleanup) => {
      const controller = new AbortController();
      onCleanup(() => controller.abort());
      report.value = null;
      error.value = '';
      if (!key) return;
      try {
        const response = await fetch('/api/projects/' + id + '/assets/' + key, {signal: controller.signal});
        if (!response.ok) throw new Error();
        const result = associatedReport(await response.json(), props.doc);
        if (!result) throw new Error();
        if (!controller.signal.aborted) report.value = result;
      } catch {
        if (!controller.signal.aborted) error.value = 'Přiřazené posouzení se nepodařilo načíst.';
      }
    }, {immediate: true});
    const transfer = ref(null);
    const transferAsset = computed(() => [...(props.doc.evidence || [])].reverse()
      .find(asset => asset.kind === 'document' && asset.filename === transferName));
    watch(() => [report.value, transferAsset.value?.id], async ([current, key], previous, onCleanup) => {
      const controller = new AbortController();
      onCleanup(() => controller.abort());
      transfer.value = null;
      if (!current || !key) return;
      try {
        const response = await fetch('/api/projects/' + props.doc.id + '/assets/' + key, {signal: controller.signal});
        if (response.ok) {
          const checked = associatedTransfer(await response.json(), current);
          if (!controller.signal.aborted) transfer.value = checked;
        }
      } catch {
        // The separately attached annual report remains available.
      }
    }, {immediate: true});
    return {native, report, error, transfer, transferAsset, format: v => number.format(v)};
  },
  template: `<article v-if="native" class="chart-card" aria-label="Výsledek výpočtu PENB">
    <h2>{{native.complete ? 'Nepodepsaný PENB' : 'Pracovní průkaz energetické náročnosti'}}</h2>
    <p>Výpočet budovy a reference · revize {{native.revision}}</p>
    <a class="primary" :href="native.url">Stáhnout {{native.complete ? 'nepodepsaný PENB' : 'pracovní průkaz'}} v PDF</a>
    <p v-if="report && report.record.model_revision < native.revision"><a :href="'/api/projects/'+doc.id+'/assets/'+report.pdf.id">Dřívější posouzení · revize {{report.record.model_revision}}</a></p>
  </article><article v-else-if="report" class="chart-card" aria-label="Energetické posouzení budovy">
    <h2>Energetické posouzení budovy</h2>
    <p>Pracovní nepodepsaný protokol · výpočet z modelu revize {{report.record.model_revision}}</p>
    <p><strong>Předběžná třída {{report.record.energy_class}}</strong> · neobnovitelná primární energie
      {{format(report.record.primary_kwh_m2)}} kWh/(m²·rok)</p>
    <p>Potřeba tepla na vytápění {{format(report.record.heat_kwh)}} kWh/rok ·
      celková dodaná energie {{format(report.record.delivered_kwh)}} kWh/rok</p>
    <a class="primary" :href="'/api/projects/'+doc.id+'/assets/'+report.pdf.id">Stáhnout protokol PDF</a>
    <section v-if="transfer">
      <h3>Mezizónový přenos tepla · funkční a ověřený</h3>
      <p>Výpočet revize {{report.record.model_revision}}. Přenos přes příčky a vnitřní výplně byl ověřen
        za všech 8 760 hodin. Hodnocená budova má {{transfer.actual.partitions}} ověřených konstrukcí,
        reference {{transfer.reference.partitions}}.</p>
      <a :href="'/api/projects/'+doc.id+'/assets/'+transferAsset.id">Protokol ověření po konstrukcích</a>
    </section>
    </article><p v-else-if="error" role="alert">{{error}}</p>`
};
