"""Selected actual and purpose-specific reference method source record.

Runtime recomputes arithmetic and checks source/code identity, neverJUnitPASS.
Root reviewed scope, active-branch, typed sources and per-role arithmetic binding.
"""
METHOD = 'CSN730331-1:2020-selected-gas-H-only-seasonal-A4-A20-A24-A13-v1'
REFERENCE_METHOD = 'CZ264:2024-table1-inside-heating-explicit-pump-mean-v1'
SOURCE_REVIEW = [{'source': 'CSN730331-1:2020',
  'url': 'https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511032',
  'locator': 'A.1.1 pp13–15; selectedA4 rowp15',
  'finding': 'Constant seasonalHi efficiency; selected natural-gasH-only condensing/modulating '
             'boiler<=35kW:1.03. No duplicated emission/distribution control loss.',
  'primary_receipt_sha256': '8554648e0cb6b9c08af82270cabb7c0e50caf40bb8ebf7b225010c121c6030db'},
 {'source': 'CSN730331-1:2020',
  'url': 'https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511032',
  'locator': 'A.1.3.1/A20p20;A24p22;A.1.5/A13p25;A31p26',
  'finding': 'Selected typical distribution/emission.92/.88 require exact physical conditions. '
             'Auxiliary uses operating-mean powers times sourced operating time; pump-type.83 is not an '
             'arbitrary nameplate-to-mean conversion.',
  'primary_receipt_sha256': '69a0e87dfc1a970ac226e9cc8e7e32965c03047d62043fd6f16351cf8cbc18f1'},
 {'source': 'Vyhlaska264/2020 amended222/2024',
  'url': 'https://e-sbirka.gov.cz/sb/2020/264?zalozka=text',
  'locator': 'Annex1Table1 heating/auxiliary rows andnote1; currenteffective2024-09-01',
  'finding': 'Whole-building referenceHi generation.92, inside-system distribution.90, emission.88, '
             'variablepump control.54. Meanbase/time are explicit sourced operands '
             'underCSN730331-1A.1.5.1.1pp25–27; the control factor is applied once. No '
             'nameplate-to-mean inference.',
  'primary_receipt_sha256': '497e17d567c82769911fe87db6145fc8b0344be16c912d85d280ae2e63c05cd9'}]
REVIEWED_DEPENDENCIES = {'penb_seasonal_gas.py': '89195142b4e03f4cca0fd2723545011898f7f710aaabd764b795266cbbc2a417',
 # Re-reviewed against all ten preserved source-baseline181 dependencies.
 # Source/generator/auxiliary/fuel/reference arithmetic and selected H ASTs
 # stay unchanged; actual A13 now checks grid+onsite PV as one gross pump
 # demand in the separately bounded no-storage/no-export-benefit branch.
 # That carrier check does not accept PV: only a fresh independent PV result
 # receipt may compose it with the still-required source/H/TV/VZT proofs.
 # Six prescribed8760h cases retain every H gas/aux value exactly.
 # See artifacts/penb-pv-accounting-2026-10-27/scope001/H-dependency-refresh.json.
 'penb_assessment_models.py': 'f1367fac990a3c38d029539c0ec3d568d8937a2d74b544aeb546cfa1893b9af8',
 'penb_assessment_calc.py': '6eed8b5deeaa5397a7379f69345c39bec2f0bbd1c46e00606f2433a8afc7c77e',
 'penb_verification_scope.py': '459cd04019183777f576c0b79eec8ef1e45c1df410848170b26f402695444b2b',
 'penb_systems.py': 'a5e72cca8348f2ed364514edb62312280aec78f2ece11ed54284a24d666ccea5',
 'penb_auxiliary.py': '3d9ba812b6b265fd3fce69ce651c5348dbde71d08ae2dc6cfd33457312412984',
 'penb_fuel_basis.py': '3d34726558b3ff16c1013f9de277c58842129ee0c02eb333d664659352ba67e3',
 'penb_normative.py': '5f5fd390130d2b1b2fbf37e8b7c871145d8f076f252c62a4eccd9c7c9adfafa3',
 'models.py': '1895ab28ed700c6435f86e178d1fd9117042f2cc430d1c03386a1fd5c06fdf5f',
 'penb_equipment_metadata.py': '5c53de84b21d6b90b864024c3d69dd182e513ab18a204eebe18acac45da55f3c'}

# Solar-source metadata and conditional solar receipt reviewed without H/TV arithmetic changes;
# artifacts/penb-solar-2026-10-27/source001/heating-source-preservation-review.json
# New PV/export/battery opt-ins reviewed separately against point3 sources.
# Six identical source-bound8760h gas cases retain every original value;
# thirteen H/TV/auxiliary AST definitions are unchanged. New inactive branches
# do not broaden the gas method; battery accounting requires its own proof.
# artifacts/penb-systems-step4-2026-10-28/preservation/attempt003/gas-six-case-preservation.json

# Additive cooling report hooks reviewed against released point4 scope.
# Inactive cooling leaves the whole scope and positive gas proof identical.
# artifacts/penb-remaining-methods-2026-10-28/integration/cooling-dependency-review.json

# Current homogeneous preheater is an opt-in with its own norm/operator proof;
# original gas/auxiliary/reference arithmetic is not accepted by that proof.
# Root reviewed the four exact diffs against baseline001: only typed input,
# actual-only router/reference reset, signed room mixing and bounded scope
# composition changed. Six old8760 cases retain all1,370,488 numeric values.
# artifacts/penb-thermal-store-2026-10-28/preservation/attempt001/six-gas-service-preservation.json

# Source-reviewed opt-in EN15316-2 main port; inactive legacy arithmetic is unchanged.
# See artifacts/penb-emission-main-2026-10-29/glue-peer-review001/receipt001.json
# and legacy-service001/receipt.json (six cases,1370488 exact numeric values).
# This refresh preserves only the old reviewed branches, not new-method approval.

# Inactive upstream additions independently checked against pinned originals;
# glue-peer-review002/receipt001.json under penb-emission-main-2026-10-29.
# Energy AST preserved; Document hashes must be refreshed, never inherited.
# No active-AHU or populated-document-metadata method approval is granted.
