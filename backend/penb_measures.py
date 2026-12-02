"""Public §7 scalar arithmetic on supplied assessments, no simulation.

Annual monetary cost differences and primary-energy comparisons are separate
inputs. This helper does not authenticate them or accept their energy method.
"""
import math
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis


class EconomicComparison(Model):
    comparison: Literal['alternative_investment','non_alternative_replacement']
    investment_czk: float = Field(ge=0,le=1e14)
    annual_saving_czk: float = Field(ge=-1e14,le=1e14,
        description='Konečný rozdíl ročních peněžních nákladů výchozího a posuzovaného stavu v Kč/rok; nula ani nárůst nákladů nejsou chybějící údaj. Nejde o úsporu energie v kWh ani neobnovitelné primární energie.')
    lifetime_years: float = Field(gt=0,le=500)
    basis: Basis


class Alternative(Model):
    id: str = Field(min_length=1,max_length=100)
    system: Literal['renewables','cogeneration','district_heat','heat_pump']
    technically_feasible: bool
    technical_basis: Basis
    economics: EconomicComparison | None = None
    before_nonrenewable_primary_kwh: float | None = Field(default=None,ge=-1e14,le=1e14)
    after_nonrenewable_primary_kwh: float | None = Field(default=None,ge=-1e14,le=1e14)
    energy_calculation_basis: Basis | None = None
    @model_validator(mode='after')
    def comparisons(self):
        if self.technically_feasible and self.economics is not None:
            expected='non_alternative_replacement' if self.system=='district_heat' else 'alternative_investment'
            if self.economics.comparison!=expected:raise ValueError('Ekonomické porovnání neodpovídá druhu alternativy podle §7(2).')
        if (self.before_nonrenewable_primary_kwh is None)!=(self.after_nonrenewable_primary_kwh is None):raise ValueError('Ekologické porovnání vyžaduje oba výpočtové stavy.')
        if self.before_nonrenewable_primary_kwh is not None and self.energy_calculation_basis is None:raise ValueError('Porovnání primárních energií vyžaduje původ obou výpočtů.')
        return self


def calculate(case:Alternative):
    result=dict(id=case.id,system=case.system,technical=case.technically_feasible,
        economic=None,ecological=None,simple_payback_years=None,all_feasible=None,
        source_url='https://e-sbirka.gov.cz/sb/2020/264?zalozka=text',source_locator='§7(1)–(4), znění od 1. 9. 2024',
        inputs=case.model_dump(mode='json'),can_issue=False,full_czech_penb_validated=False,
        scope='Dílčí posouzení dodaných údajů; nepočítá potřeby budovy, ceny, životnosti ani technickou proveditelnost.')
    if not case.technically_feasible:
        return dict(**result,status='technically_infeasible',downstream_assessment='not_assessed',
            reason='Ekonomická a ekologická proveditelnost se podle §7(1) neposuzuje, protože technické posouzení vyloučilo instalaci nebo připojení.')
    if case.economics is not None:
        e=case.economics
        if e.annual_saving_czk>0:
            payback=e.investment_czk/e.annual_saving_czk
            if math.isfinite(payback):
                # Preserve the established finite positive-savings calculation
                # and strict lifetime boundaries exactly.
                result.update(simple_payback_years=payback,economic=(payback>e.lifetime_years if case.system=='district_heat' else payback<e.lifetime_years))
            else:
                # Inputs and lifetime (<=500 years) are finite. An overflowing
                # positive quotient exceeds that lifetime; JSON must not carry
                # infinity as a fabricated numerical payback.
                result.update(economic=case.system=='district_heat',
                    payback_status='exceeds_finite_numeric_range',
                    economic_criterion_status='assessed',
                    economic_explanation='Kladná peněžní úspora vede k návratnosti nad rozsahem konečného číselného výstupu a nad doloženou životností; číselná návratnost se nevykazuje. Přísné porovnání s životností je vyhodnoceno beze změny pravidla.')
        else:
            criterion_unresolved=case.system=='district_heat' or e.investment_czk==0
            result.update(payback_status='not_defined_nonpositive_annual_saving',
                economic_criterion_status='criterion_unresolved' if criterion_unresolved else 'assessed',
                economic_explanation=(
                    'Doložená roční peněžní úspora náhrady je nekladná; prostá doba návratnosti se nestanovuje. Vstupy jsou přijaty, ale použitelný výklad zvláštního kritéria SZTE podle §7(2) pro tuto situaci není v této metodě doložen. Nejde o požadavek změnit skutečnou úsporu na kladnou.'
                    if case.system=='district_heat' else
                    'Doložená počáteční investice je nulová a roční peněžní úspora nekladná; prostá doba návratnosti se nestanovuje. Vstupy jsou přijaty, ale použitelný výklad kritéria §7(2) pro tuto situaci není v této metodě doložen. Samotné 0/0 ani konvence plného diskontovaného peněžního toku neurčují zdejší ekonomickou proveditelnost.'
                    if e.investment_czk==0 else
                    'Doložená roční peněžní úspora je nulová nebo záporná; prostá doba návratnosti se nestanovuje a ekonomické kritérium návratnosti alternativní investice není splněno. Ekologické porovnání primárních energií se posuzuje samostatně.'))
            if not criterion_unresolved:result['economic']=False
    if case.before_nonrenewable_primary_kwh is not None:
        result['ecological']=case.after_nonrenewable_primary_kwh<=case.before_nonrenewable_primary_kwh
    if result['economic'] is not None and result['ecological'] is not None:
        result['all_feasible']=result['economic'] and result['ecological']
    result['status']='assessed' if result['all_feasible'] is not None else 'incomplete'
    result['unverified']=[]
    if case.economics is None:result['unverified'].append('Ekonomickou proveditelnost nelze určit, protože není doložený konečný rozdíl ročních peněžních nákladů, investice, životnost a správný srovnávaný systém.')
    elif result.get('economic_criterion_status')=='criterion_unresolved':result['unverified'].append(result['economic_explanation'])
    if case.before_nonrenewable_primary_kwh is None:result['unverified'].append('Ekologickou proveditelnost nelze určit, protože nejsou doložené srovnatelné hodnoty primární energie obou stavů.')
    return result
