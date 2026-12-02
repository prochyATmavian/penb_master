"""Explicit EN ISO 52010 sun path and Perez transposition component.

Original vector implementation. Public EPB 2019 workbook is an independent
reference, not a formula evaluator. Its epsilon constant 1.104 is a separate
reproduction setting; the reviewed foreign ISO table 9 prints 1.014.
DEKSOFT 8.1.4 exposes 1.041 as another explicit input. That vendor setting
is supported for identical-input diagnostics and is not silently substituted
for either reviewed reference. Full Czech choices remain unverified.
"""
import hashlib
from pathlib import Path
import numpy as np
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
COEFFICIENTS=np.array([[-.008,.588,-.062,-.060,.072,-.022],
    [.130,.683,-.151,-.019,.066,-.029],[.330,.487,-.221,.055,-.064,-.026],
    [.568,.187,-.295,.109,-.152,-.014],[.873,-.392,-.362,.226,-.462,.001],
    [1.132,-1.237,-.412,.288,-.823,.056],[1.060,-1.600,-.359,.264,-1.127,.131],
    [.678,-.327,-.250,.156,-1.377,.251]])


class Plane(Model):
    azimuth_deg:float=Field(ge=0,lt=360)
    tilt_deg:float=Field(ge=0,le=180)


class SolarInput(Model):
    source_basis:Basis
    method:Literal['ISO-52010:2017-Perez-component']
    epsilon_coefficient:Literal[1.014,1.041,1.104]
    latitude_deg:float=Field(gt=-90,lt=90)
    longitude_deg:float=Field(ge=-180,le=180)
    utc_offset_hours:float=Field(ge=-14,le=14)
    day_of_year:list[int]=Field(min_length=1,max_length=8760)
    hour_ending:list[int]=Field(min_length=1,max_length=8760)
    diffuse_horizontal_w_m2:list[float]=Field(min_length=1,max_length=8760)
    direct_normal_w_m2:list[float]=Field(min_length=1,max_length=8760)
    ground_reflectivity:float|list[float]
    planes:dict[str,Plane]=Field(min_length=1,max_length=100)

    @model_validator(mode='after')
    def same_length(self):
        n=len(self.day_of_year)
        if any(len(v)!=n for v in [self.hour_ending,self.diffuse_horizontal_w_m2,self.direct_normal_w_m2]):
            raise ValueError('Časová osa a složky ozáření musejí mít stejnou délku.')
        if isinstance(self.ground_reflectivity,list) and len(self.ground_reflectivity)!=n:
            raise ValueError('Proměnné albedo musí odpovídat časové ose.')
        return self


def calculate(case:SolarInput):
    args=case.model_dump(exclude={'source_basis','method'})
    result=transpose(**args)
    result['source_basis']=case.source_basis.model_dump(mode='json')
    result['input_sha256']=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    return result


def sun_path(day_of_year,hour_ending,latitude_deg,longitude_deg,utc_offset_hours):
    day=np.asarray(day_of_year,dtype=float);hour=np.asarray(hour_ending,dtype=float)
    if day.shape!=hour.shape or day.ndim!=1 or not len(day) or not np.isfinite(day).all() or not np.isfinite(hour).all() or np.any((day<1)|(day>365)|(hour<1)|(hour>24)|(day!=np.floor(day))|(hour!=np.floor(hour))):
        raise ValueError('Sluneční geometrie vyžaduje den 1–365 a hodinu končící 1–24 bez letního času.')
    if not np.isfinite([latitude_deg,longitude_deg,utc_offset_hours]).all() or not -90<latitude_deg<90 or not -180<=longitude_deg<=180 or not -14<=utc_offset_hours<=14:
        raise ValueError('Neplatná zeměpisná poloha nebo časové pásmo.')
    rdc=np.radians(360/365*day)
    dec=np.radians(.33281-22.984*np.cos(rdc)-.3499*np.cos(2*rdc)-.1398*np.cos(3*rdc)
        +3.7872*np.sin(rdc)+.03205*np.sin(2*rdc)+.07187*np.sin(3*rdc))
    eq=np.select([day<21,day<136,day<241,day<336],
        [2.6+.44*day,5.2+9*np.cos((day-43)*.0357),1.4-5*np.cos((day-135)*.0449),-6.3-10*np.cos((day-306)*.036)],default=.45*(day-359))
    solar_time=hour-eq/60-(utc_offset_hours-longitude_deg/15)
    omega=np.radians((15*(12.5-solar_time)+180)%360-180)
    lat=np.radians(latitude_deg)
    sin_alt=np.sin(dec)*np.sin(lat)+np.cos(dec)*np.cos(lat)*np.cos(omega)
    altitude=np.maximum(np.degrees(np.arcsin(np.clip(sin_alt,-1,1))),0)
    altitude=np.where(altitude<.0001,0,altitude)
    east=np.cos(dec)*np.sin(omega)
    north=np.cos(lat)*np.sin(dec)-np.sin(lat)*np.cos(dec)*np.cos(omega)
    azimuth=(np.degrees(np.arctan2(east,north))+360)%360
    return dict(declination_rad=dec,omega_rad=omega,latitude_rad=lat,altitude_deg=altitude,
        raw_sine_altitude=sin_alt,azimuth_north_clockwise_deg=azimuth,
        equation_of_time_minutes=eq,day_of_year=day)


def transpose(day_of_year,hour_ending,diffuse_horizontal_w_m2,direct_normal_w_m2,planes,*,
              latitude_deg,longitude_deg,utc_offset_hours,ground_reflectivity=.2,epsilon_coefficient=1.014):
    geometry=sun_path(day_of_year,hour_ending,latitude_deg,longitude_deg,utc_offset_hours)
    dhi=np.asarray(diffuse_horizontal_w_m2,dtype=float);dni=np.asarray(direct_normal_w_m2,dtype=float)
    if dhi.shape!=geometry['day_of_year'].shape or dni.shape!=dhi.shape or not np.isfinite(dhi).all() or not np.isfinite(dni).all() or np.any((dhi<0)|(dhi>3000)) or np.any((dni<0)|(dni>3000)):
        raise ValueError('Vyžadují se konečné nezáporné DHI a přímé NORMÁLOVÉ ozáření DNI stejné délky.')
    rho=np.broadcast_to(np.asarray(ground_reflectivity,dtype=float),dhi.shape)
    if not np.isfinite(rho).all() or np.any((rho<0)|(rho>1)) or epsilon_coefficient not in [1.014,1.041,1.104]:
        raise ValueError('Neplatné albedo nebo nerozlišená konstanta epsilon normy a vzoru EPB.')
    altitude=geometry['altitude_deg'];ar=np.radians(altitude);zen=np.pi/2-ar
    mass=np.where(altitude<10,1/(np.sin(ar)+.15*(altitude+3.885)**-1.253),1/np.maximum(np.sin(ar),1e-300))
    extra=1370*(1+.033*np.cos(np.radians(360/365*geometry['day_of_year'])))
    eps=np.divide(dni,dhi,out=np.zeros_like(dni),where=dhi>0)/(1+epsilon_coefficient*ar**3)+1
    eps=np.where(dhi>0,eps,999.)
    brightness=mass*dhi/extra
    index=np.searchsorted(np.array([1.065,1.230,1.500,1.950,2.800,4.500,6.200]),eps,side='right')
    c=COEFFICIENTS[index];c=np.where((dhi>0)[:,None],c,0)
    f1=np.maximum(0,c[:,0]+c[:,1]*brightness+c[:,2]*zen)
    f2=c[:,3]+c[:,4]*brightness+c[:,5]*zen
    b=np.maximum(np.cos(np.radians(85)),np.cos(zen))
    dec=geometry['declination_rad'];omega=geometry['omega_rad'];lat=geometry['latitude_rad'];result={}
    for key,plane in planes.items():
        az=plane['azimuth_deg'];tilt=plane['tilt_deg']
        if not np.isfinite([az,tilt]).all() or not 0<=az<360 or not 0<=tilt<=180:raise ValueError('Neplatná orientace roviny.')
        gamma=np.radians(180-az);beta=np.radians(tilt)
        cos_inc=(np.sin(dec)*np.sin(lat)*np.cos(beta)-np.sin(dec)*np.cos(lat)*np.sin(beta)*np.cos(gamma)
            +np.cos(dec)*np.cos(lat)*np.cos(beta)*np.cos(omega)
            +np.cos(dec)*np.sin(lat)*np.sin(beta)*np.cos(gamma)*np.cos(omega)
            +np.cos(dec)*np.sin(beta)*np.sin(gamma)*np.sin(omega))
        a=np.maximum(cos_inc,0)
        direct=dni*a
        circum=dhi*f1*a/b
        sky=dhi*((1-f1)*(1+np.cos(beta))/2+f1*a/b+f2*np.sin(beta))
        ground=(dhi+dni*np.sin(ar))*rho*(1-np.cos(beta))/2
        diffuse=sky-circum+ground
        horizontal_delta=(direct+sky+ground)-(dhi+dni*np.sin(ar)) if tilt==0 else None
        result[key]=dict(total_w_m2=(direct+sky+ground).tolist(),diffuse_w_m2=diffuse.tolist(),
            direct_and_circumsolar_w_m2=(direct+circum).tolist(),negative_total_values=int(np.sum(direct+sky+ground<0)))
        if horizontal_delta is not None:
            result[key]['maximum_horizontal_identity_deviation_w_m2']=float(np.max(np.abs(horizontal_delta)))
            result[key]['low_sun_identity_note']='Perez denominator is limited by cos(85°); below 5° the horizontal expression need not equal DHI + DNI sin(altitude), and source data are not silently renormalized.'
    return dict(planes=result,geometry={k:geometry[k].tolist() for k in ['altitude_deg','azimuth_north_clockwise_deg','equation_of_time_minutes']},
        epsilon_coefficient=epsilon_coefficient,epsilon_angle='solar_altitude',
        nonzero_radiation_below_midpoint_horizon=int(np.sum((altitude==0)&((dhi>0)|(dni>0)))),
        method='EN-ISO-52010-1-2017-sun-path-Perez',implementation_sha256=IMPLEMENTATION_SHA256,
        reference_mode={1.104:'EPB-2019-k1.104',1.014:'ISO-2017-k1.014-foreign-clause-reviewed',
            1.041:'DEKSOFT-8.1.4-explicit-input-k1.041-not-normative-acceptance'}[epsilon_coefficient],
        international_equations_reviewed=epsilon_coefficient==1.014,
        source_review=dict(document='BS EN ISO 52010-1:2017',locator='6.4.1 and 6.4.4; tables 8–9',
            url='https://www.scribd.com/document/1056255224/BS-EN-ISO-52010-1-2017-2026-06-28-10-55-53-AM',
            czech_adoption='ČSN EN ISO 52010-1:2022, 515061; idt ISO/EN 2017 confirmed in official Czech preview',
            complete_czech_choices_verified=False),
        input_radiation='DHI horizontal, DNI normal; no implicit conversion from horizontal beam.',
        full_czech_penb_validated=False,can_issue=False)
