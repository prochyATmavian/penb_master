"""Pure caption contracts; no new plant, fuel allocation or annual solver."""
from copy import deepcopy

import pytest

from backend import penb_assessment_pdf as pdf


def source():
    systems={'active_systems_design':{
        'chp':{'actual':{'role':'actual','system_id':'CHP-source','fuel_carrier':'gas',
                        'heat_service_priority':['heating','dhw','humidity']}},
        'chp_backup':{'actual':{'heating':'absent','dhw':'absent','humidity':'absent'}}},
        'CHP_annual_physical':{'role':'actual','system_id':'CHP-source','declared_fuel_carrier':'gas'}}
    technical={'cogeneration':[{'role':'actual','system_id':'CHP-source','services':['heating','dhw']}]}
    return systems,technical


def test_current_consumed_CHP_caption_never_uses_legacy_boiler_or_performance_slot():
    systems,technical=source();before=deepcopy((systems,technical))
    systems['unused_legacy_generator']={'kind':'boiler','performance':1.}
    texts=pdf.consumed_chp_working_descriptions(systems,technical)
    assert set(texts)=={'heating','dhw'}
    for text in texts.values():
        assert 'Kogenerační jednotka CHP-source / Zemní plyn' in text
        assert 'doloženého diagramu zatížení' in text
        assert 'Kotel' not in text and '1.0' not in text
        assert 'záložní zdroj pro tento účel není deklarován' in text
    systems.pop('unused_legacy_generator')
    assert (systems,technical)==before


def test_backup_description_comes_from_explicit_declaration_not_annual_zero():
    systems,technical=source()
    systems['active_systems_design']['chp_backup']['actual'].update(heating='base_heating_source',dhw='base_DHW_source')
    for amount in (0.,120.):
        systems['CHP_annual_physical']['annual_backup_by_service_kwh']={'heating':amount,'dhw':amount}
        texts=pdf.consumed_chp_working_descriptions(systems,technical)
        assert all('Doložený záložní zdroj' in text for text in texts.values())
        assert all('není deklarován' not in text for text in texts.values())


def test_installed_purpose_is_not_inferred_from_capability_or_annual_output():
    systems,technical=source()
    technical['cogeneration'][0]['services']=['heating']
    systems['CHP_annual_physical']['annual_heat_by_service_kwh']={'heating':0.,'dhw':900.,'humidity':0.}
    assert set(pdf.consumed_chp_working_descriptions(systems,technical))=={'heating'}


@pytest.mark.parametrize('mutation',['profile_role','physical_role','system_id','fuel','missing_record','bad_backup','unserved_purpose'])
def test_working_caption_rejects_wrong_current_source(mutation):
    systems,technical=source()
    if mutation=='profile_role':systems['active_systems_design']['chp']['actual']['role']='classification'
    elif mutation=='physical_role':systems['CHP_annual_physical']['role']='classification'
    elif mutation=='system_id':systems['CHP_annual_physical']['system_id']='other'
    elif mutation=='fuel':systems['CHP_annual_physical']['declared_fuel_carrier']='electricity'
    elif mutation=='missing_record':technical['cogeneration']=[]
    elif mutation=='bad_backup':systems['active_systems_design']['chp_backup']['actual']['heating']='assume_boiler'
    else:systems['active_systems_design']['chp']['actual']['heat_service_priority']=['dhw']
    with pytest.raises(ValueError):pdf.consumed_chp_working_descriptions(systems,technical)


def test_non_CHP_path_has_no_new_working_description_or_default_plant():
    assert pdf.consumed_chp_working_descriptions({}, {})=={}


def test_generic_electricity_carrier_is_not_a_physical_grid_import_claim():
    assert pdf.ENERGY['electricity']=='Elektřina'
    assert 'ze sítě' not in pdf.ENERGY['electricity']


def test_documentary_generator_kinds_are_human_readable_without_wattage_inference():
    assert pdf.GENERATORS['lighting']=='Osvětlení'
    assert pdf.GENERATORS['active_AHU']=='Aktivní VZT'
    assert pdf.GENERATORS['cogeneration']=='Kogenerační jednotka'


def test_physical_AHU_labels_and_estimated_ratings_are_not_merged_or_called_documentary():
    row=dict(system_id='SYS',physical_device_id='U1',nominal_output_origin='estimated',
        nameplate_source_basis=dict(title='Authored estimate',locator='source paragraph',sha256='a'*64),
        nameplate_estimate_note='Fictional specialist estimate used only in this caption fixture.')
    assert pdf.active_ahu_label(row)=='SYS / U1'
    assert pdf.active_ahu_label(dict(system_id='legacy'))=='legacy'
    note=pdf.active_ahu_rating_note(row)
    assert 'odborný odhad'in note and 'nikoli doložený výrobní štítek'in note
    assert 'Výkon je doložený štítkový údaj'not in note
    row.pop('nameplate_estimate_note')
    with pytest.raises(ValueError):pdf.active_ahu_rating_note(row)
