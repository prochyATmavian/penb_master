"""Authored hand calculations for read final-edition equations, not etalons."""
import hashlib,json,math
from pathlib import Path
from . import penb_pipe,penb_dhw_distribution,penb_solar_weather,penb_foreign_review

DATA=Path(__file__).resolve().parents[1]/'validation/penb/foreign-methods-2017'


def run():
    manifest=json.loads((DATA/'source.json').read_text());path=DATA/manifest['cases_file']
    if path.parent!=DATA or hashlib.sha256(path.read_bytes()).hexdigest()!=manifest['cases_sha256']:
        raise ValueError('Změněné ruční kontrolní příklady zahraničních normových metod.')
    rows=[]
    for case in json.loads(path.read_text()):
        if case['kind']=='pipe':r=penb_pipe.calculate(penb_pipe.Geometry.model_validate(case['input']))
        elif case['kind']=='dhw':r=penb_dhw_distribution.calculate(penb_dhw_distribution.Hour.model_validate(case['input']))
        elif case['kind']=='weather':r=penb_solar_weather.calculate(penb_solar_weather.Weather.model_validate(case['input']))
        else:raise ValueError('Neznámý druh kontrolního příkladu.')
        checks=[]
        for metric,expected in case['expected'].items():
            value=r
            for part in metric.split('.'):
                value=value[int(part)] if isinstance(value,list) else value[part]
            error=value-expected
            checks.append(dict(metric=metric,calculated=value,hand_calculation=expected,deviation=error,
                passed=math.isfinite(value) and abs(error)<=1e-9*max(1,abs(expected)),
                numerical_check_relative_tolerance=1e-9,tolerance_is_normative=False))
        rows.append(dict(id=case['id'],checks=checks,all_hand_checks_passed=all(c['passed'] for c in checks),
            full_normative_acceptance=False,independently_published_targets=False,locator=case['locator']))
    checks=[c for r in rows for c in r['checks']]
    return dict(kind='authored_hand_checks_of_foreign_final_equations',
        cases=rows,checks=len(checks),passed_checks=sum(c['passed'] for c in checks),all_hand_checks_passed=all(c['passed'] for c in checks),
        independently_published_acceptance_cases=0,complete_czech_penb_validated=False,can_issue=False,
        cases_sha256=manifest['cases_sha256'],source_review=penb_foreign_review.register(),
        meaning='Ruční příklady kontrolují vybrané přečtené rovnice a fyzikální bilance; nejsou zveřejněné normové etalony ani nezávislá přejímka celého PENB.')
