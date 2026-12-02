"""Exact element assignments; never average construction or glazing properties."""
from copy import deepcopy

KINDS={'wall','roof','floor','window','door','internal','attic-ceiling'}


def kind(key, construction):
    value=construction.kind or (key if key in KINDS else None)
    if value is None:raise ValueError('Vlastní typ konstrukce vyžaduje výslovný kind: '+key)
    return value


def resolve(audit, config):
    """Resolve both faces of a physical contact and reject stale/foreign IDs."""
    surfaces={f['source_surface']:f for f in audit['surfaces']}
    peers={f['peer_surface']:f['source_surface'] for f in audit['surfaces'] if f.get('peer_surface')}
    openings={o['source_opening']:o for o in audit['openings']}
    op_peers={o['peer_opening']:o['source_opening'] for o in audit['openings'] if o.get('peer_opening')}
    for o in audit['openings']:
        for original in o.get('original_opening_ids',[]):
            if original in openings or original in op_peers and isinstance(op_peers[original],str):
                raise ValueError('Zdrojový identifikátor otvoru koliduje s jinou fyzickou výplní: '+original)
            op_peers.setdefault(original,[]).append(o['source_opening'])
    def assignments(values, ids, aliases, label):
        result={}
        for ident,key in values.items():
            targets=aliases.get(ident,ident)
            targets=targets if isinstance(targets,list) else [targets]
            if any(canonical not in ids for canonical in targets):raise ValueError('Přiřazení odkazuje na neexistující '+label+': '+ident)
            if key not in config.constructions:raise ValueError('Přiřazení odkazuje na neexistující konstrukci: '+key)
            for canonical in targets:
                if canonical in result and result[canonical]!=key:raise ValueError('Protější líce téže fyzické konstrukce mají rozdílné přiřazení: '+canonical)
                result[canonical]=key
        return result
    smap=assignments(config.surface_constructions,surfaces,peers,'plochu')
    omap=assignments(config.opening_constructions,openings,op_peers,'výplň')
    result=deepcopy(audit);used=set()
    for f in result['surfaces']:
        if f['construction']=='open-passage':
            if f['source_surface'] in smap:raise ValueError('Otevřený průchod nelze překrýt konstrukcí.')
            continue
        if f['opaque_area_m2']<=1e-9:
            if f['source_surface'] in smap:raise ValueError('Přiřazení neprůsvitné konstrukce nemá na ploše žádnou skutečnou plochu: '+f['source_surface'])
            continue
        key=smap.get(f['source_surface'],f.get('source_construction_id',f['construction']))
        if key not in config.constructions:raise ValueError('Chybí konstrukce skutečné plochy '+f['source_surface']+': '+key)
        k=kind(key,config.constructions[key])
        if k!=f['construction']:raise ValueError('Typ přiřazené konstrukce neodpovídá ploše '+f['source_surface']+': '+k)
        f.update(assigned_construction=key,construction_kind=k);used.add(key)
    for o in result['openings']:
        expected='window' if o['kind']=='Window' else 'door'
        key=omap.get(o['source_opening'],o.get('source_construction_id',expected))
        if key not in config.constructions:raise ValueError('Chybí typ výplně '+o['source_opening']+': '+key)
        k=kind(key,config.constructions[key])
        if k!=expected:raise ValueError('Přiřazení zaměňuje okno, dveře nebo neprůsvitnou konstrukci: '+o['source_opening'])
        o.update(assigned_construction=key,construction_kind=k);used.add(key)
    if used-set(config.reference_un20):raise ValueError('Chybí referenční U pro použitý typ konstrukce.')
    result['construction_assignments']=dict(surfaces={f['source_surface']:f['assigned_construction'] for f in result['surfaces'] if 'assigned_construction' in f},
        openings={o['source_opening']:o['assigned_construction'] for o in result['openings']},
        used_construction_ids=sorted(used))
    return result
