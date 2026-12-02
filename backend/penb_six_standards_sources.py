"""Authored selected-source observations for six user-supplied standards.

Delivery, legibility of selected clauses, complete photographic page inventory,
implementation and independent validation are separate observations. This file
contains no photographed pages, complete text, user credentials or entitlement.
It does not extend any existing method acceptance or vendor-parity decision.
"""
from copy import deepcopy

REVIEWED_ON = '2026-10-29'
ARTIFACT = 'artifacts/penb-six-standards-2026-10-29/'


def _document(designation, pages, sha256, byte_count, review, printed_pages,
              *, missing=(), duplicates=()):
    return dict(observed_on=REVIEWED_ON, designation=designation,
        access='user_provided_photographic_pdf', pages=pages, source_supplied=True,
        source_sha256=sha256, source_bytes=byte_count,
        direct_visual_reading=True, selected_clauses_read=True, full_text_read=False,
        complete_document_supplied=False, complete_content_inventory_verified=False,
        completeness_status='known_missing_printed_pages' if missing else 'not_fully_inventoried',
        missing_printed_pages=list(missing), duplicate_printed_pages=list(duplicates),
        source_review_artifact=ARTIFACT+review, printed_pages_read=list(printed_pages),
        protected_original_touched=False, norm_pages_or_fulltext_retained=False,
        method_implementation_verified=False, whole_PENB_accepted=False,
        native_vendor_parity=False, can_issue=False)


USER_DOCUMENTS = {
    '505870': _document('ČSN EN15316-2:2018',49,
        '6179155953d6a65a104129c36a333de0cf684ee7924fdb66c12698d141469fe3',196051370,
        'emission-local001/source-read-review001.json',[15,17,18,19,20,21,22,23,24,38,44]),
    '72612': _document('ČSN73 0540-3:2005',96,
        '0064f75c49fd7d2a9d2d4825bdd48dc958c4dac2b8b1c2aba20fbb25e90a58d0',395402389,
        'material-dynamics001/source-review001.json',[*range(12,22),*range(24,30),31]),
    '507306': _document('ČSN EN15316-4-8:2019',56,
        'e0d5f70ad8668f14d0d49b836f5393b74ffb55cb797b806556895d07ec585ac2',215946949,
        'emission-local001/source-read-review001.json',[15,16,17,20,22,24,25,26,27,29,30,32,33,34,35,36],
        missing=[23,31],duplicates=[22,30]),
    '504684': _document('ČSN EN15459-1:2018',52,
        '9ee28b58aca7f331ff922cb797aa24cc077c1c8cd79c18b38cecaf1306f7256d',185790780,
        'economics-cold-store001/source-read-review002.json',[19,20,21,22,23,24,30,31]),
    '503688': _document('ČSN EN ISO13786:2018',36,
        '3a8b99c8afc21608c48a956635576e6e5c0409f1962789d87b61baa7a4bbdb22',105042348,
        'material-dynamics001/source-review001.json',range(1,19)),
    '514567': _document('ČSN EN16798-15:2022',32,
        '1540746be29024d7edcef282cb6498590c6635cfef7439d4e7f447c3c2ca5688',130880394,
        'economics-cold-store001/source-read-review002.json',[14,18,19,20,21,22,23,24],
        missing=[15],duplicates=[14]),
}


def _corrected_document(key, sha256, byte_count, path, newly_read, photos):
    """Keep the original gap observation while binding the delivered repairs.

    Three corrected leaves do not prove completeness of the entire standard.
    The working PDF remains local; this registry contains only its identity.
    """
    row = USER_DOCUMENTS[key]
    row['original_source_quality'] = dict(source_sha256=row['source_sha256'],
        source_bytes=row['source_bytes'], missing_printed_pages=row['missing_printed_pages'],
        duplicate_printed_pages=row['duplicate_printed_pages'],
        source_review_artifact=row['source_review_artifact'])
    row.update(source_sha256=sha256, source_bytes=byte_count,
        private_working_pdf_path=path, private_working_pdf_contains_user_photos=True,
        missing_printed_pages=[], duplicate_printed_pages=[],
        completeness_status='identified_photo_gaps_closed_remaining_inventory_unverified',
        known_photo_gaps_closed=True, replacement_photo_sha256=photos,
        repair_manifest_sha256='662ce8f64ba3d9c677aecb4be209a70153cf884440c0d127d605ff5d63bee798',
        source_review_artifact='artifacts/penb-photo-corrections-2026-10-29/source001/repair-manifest001.json',
        printed_pages_read=sorted(set(row['printed_pages_read']) | set(newly_read)))


_corrected_document('507306',
    'd70ef178be4a57ecf301129e83c2e7f44946dccc5acc5a33227c792310b5e6fe',259408562,
    'data/penb-standards/507306/photo-source-2026-10-29-repaired/output/pdf/CSN-EN-15316-4-8-2019-working-repaired.pdf',
    [23,31], {'printed23':'5bcd2b7750639aeb724da13699b4a9abf4257a25ae520442ba271e599bb4b4e9',
        'printed31':'47ed132b4e21575eddced1b795812ac26c2d1e1aba62b6246c6c4428f780d5c2'})
_corrected_document('514567',
    'e1ec05beadf75e0446a675cdf9f654e54df9d47b3bc89520b7d3498af8d7e2c2',156322629,
    'data/penb-standards/514567/photo-source-2026-10-29-repaired/output/pdf/CSN-EN-16798-15-2022-working-repaired.pdf',
    [15], {'printed15':'8ec896b09d5ec16300c25d3132be68d9dde934acb3df19a81c5622bd10cfdd8c'})

# The companion is a five-leaf private photographic bundle, not a supplied
# complete PDF or an amendment to the parent normative document.
USER_DOCUMENTS['505310'] = _document('ČSN P CEN/TR15316-6-9:2018 / CEN/TR2017',5,
    '59c25bcccb51446f78fc25f88809002901d843339857ef975ae2c64403fcf32a',9263362,
    'companion-source-review-overridden-below',range(31,36))
USER_DOCUMENTS['505310'].update(
    access='user_provided_five_photographs',
    source_identity_kind='private_photo_intake_manifest_sha256',
    photographed_page_count=5, complete_document_page_count=None,
    private_photo_bundle_sha256='d5755937d81f80b0f0a133883fa5ad2820feb2bbba0a70e83dd5e465930b21fc',
    source_review_sha256='23b255117f652cfb2a2b8b72e79112da7f7deff620fec45dc5d2dc9f09f629ef',
    source_review_artifact='artifacts/penb-local-cold-closure-2026-10-29/local002/source-review001.json',
    private_photo_directory='data/penb-standards/505310/photo-source-2026-10-29/',
    private_photos_retained=True, norm_pages_or_fulltext_retained=True,
    public_redistribution=False,
    companion_report_is_not_normative_corrigendum=True)

# Existing source-observation naming retained for callers which compose dicts.
USER_PROVIDED_DOCUMENTS = USER_DOCUMENTS


def _review(key, locators, findings):
    row = USER_DOCUMENTS[key]
    return dict(pages=row['pages'], scope='selected_clauses', last_reviewed_on=REVIEWED_ON,
        access=row['access'], direct_visual_reading=True,
        source_sha256=row['source_sha256'], source_review_artifact=row['source_review_artifact'],
        full_text_read=False, complete_document_supplied=False,
        locators=locators, findings=findings,
        implementation_or_test_count_is_not_whole_standard_acceptance=True,
        method_implementation_verified=False, whole_PENB_accepted=False,
        native_vendor_parity=False, can_issue=False)


REVIEWS = {
    '505310': _review('505310',
        ['AnnexB B.1/B.2 p31–32', 'B.3.1 p32–34', 'B.3.2/B.3.3 p34–35'],
        ['All five delivered photographs are readable; ON/OFF fuel plus useful auxiliary energy is supported by the independent derivation B.2.',
         'B.3 separates interpolated chimney/latent percentage losses, constant absolute envelope losses and flow-dependent induced ventilation; interpolating the total loss fraction is not this component-wise method.',
         'The companion supplies a source explanation for selected equations, not a published corrigendum or acceptance of every product, annual composition or Czech reference.']),
    '505870': _review('505870',
        ['6.2/6.3 selected Eq1–29 p17–24', 'B.2 p38; B.8–B.10 p44'],
        ['Period emission and explicit hourly equivalent-setpoint preparation/completion are distinct methods.',
         'Hourly completion requires two actual bound M2 calculations; a single eta multiplier does not replace them.',
         'Explicit source-selected correction factors are supported; automatic Czech AnnexA/B choice and complete method coverage are not asserted.']),
    '72612': _review('72612',
        ['12–16 (PDF85–81): conductivity/storage Eq1–6/9–10 and applicability',
         '24–29 (PDF73–68): winter Table1 and Eq30–31; Varnsdorf p25/PDF72',
         'A.1 selected six concrete rows p31/PDF66'],
        ['Only selected source-bound concrete material rows, declared conductivity conversions and heat storage are implemented.',
         'Winter design temperature is separate from annual weather and is not a silent local climate guess.',
         'Complete material and climate table inventories or automatic suitability of a selected row are not asserted.']),
    '507306': _review('507306',
        ['selected corrected ON/OFF coefficients p15–17,20,22–27', 'minimum/modulating source p29–33; repaired p23/31',
         '8.2/8.3 noncondensing stove p29–30,32–36'],
        ['User replacement photographs close identified printed23/31 gaps; the source registry binds the repaired working PDF and preserves original gap history.',
         'Raw loss derivation, source-derived ON/OFF, minimum-load corrections and selected modulating dispatch are separately typed components with physical energy balances.',
         'Printed Eq61 and69 require explicit literal/contextual choices; an algorithmically reproduced equation is not normative acceptance when physical loss components do not balance.',
         'The separate interval and source-owned annual composition preserve nonzero useful auxiliary heat, fuel/electricity ports and true excess room heat; this does not validate discrete multistage operation or every annual/reference allocation.',
         'Companion CEN/TR15316-6-9 AnnexB p31–35 is now supplied as five readable photographs; its component-wise modulation method is distinct from the retained total-loss interpolation experiment.']),
    '504684': _review('504684',
        ['5.3.1.4–5 Eq1/2 p19–20', '5.3.4.1 Eq3–6/Figure3 p21–22', '6.4.6.1–3 Eq7 p30', '6.4.7 Eq8–10 p31'],
        ['Real annual global cost, explicit component replacements, supplied terminal residual and common-boundary payback are separate from statutory PENB energy indicators.',
         'Printed Eq3/6 elapsed-life fraction conflicts with remaining-life text6.4.6.2 and the depreciation figure; provided residual or an explicitly disclosed text-selected interpretation avoids a silent correction.',
         'No national tariff, discount/lifetime default, full native global-cost equivalence or economic eligibility is inferred.']),
    '503688': _review('503688',
        ['selected periodic layer/element matrices and heat-storage definitions p1–18'],
        ['Periodic material/construction properties are not ISO52016 air/furniture capacity and do not automatically replace referenceCR165.',
         'Source-selected matrix and effective-thickness calculations have independent component witnesses; arbitrary assembly suitability and whole thermal simulation require their own acceptance.']),
    '514567': _review('514567',
        ['6.2/6.4 source and storage types p14; repaired p15 Table5/6', '6.5 Eq1–30 p18–23', '6.6.4 Eq31–40 p24'],
        ['The user replacement photograph closes identified printed15 gap; no repeat photograph is needed for the observed manufacturer-data table.',
         'Product/interval-loss/pump operands and explicit hourly state trajectories are separate from the retained cyclic constant-condition Eq31 calculator.',
         'Cold-water and restricted constant-gradient ice states retain capacities and unapplied exchanges; a separate declared controller consumes explicit charging decisions, hydraulic and heat-exchanger limits rather than inferring them.',
         'PCM source sign/enthalpy inconsistencies remain disclosed physical interpretations rather than literal normative-method acceptance.',
         'CzechNP2 identifies the second Eq10 expression as probably redundant; inconsistent monthly in/out labels are not silently turned into a pump/runtime predictor.',
         'Thermal extraction ports remain separate from compressor electricity and assessed-room heat recovery.']),
}


def user_document_observation(catalogue_number):
    return deepcopy(USER_DOCUMENTS.get(catalogue_number))


def selected_review(catalogue_number):
    return deepcopy(REVIEWS.get(catalogue_number))
