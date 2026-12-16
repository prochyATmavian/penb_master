"""Independent drafts and revision tokens for the original interview and each V2 scenario."""
from . import building, contract, model_extract, records
from .engine import penb

V1="v1"


def check(variant):
    if variant not in (V1,*model_extract.STATES):
        raise ValueError("Vyberte verzi dotazníku a hodnocený stav.")
    return variant


def current(folder):
    selected=check(records.read(folder/"interview-version.json",V1))
    if selected!=V1:
        ex=records.read(folder/"extraction.json",{})
        if not ex or not model_extract.load(folder,ex):
            return V1
    return selected


def select(folder,variant,ex):
    check(variant)
    if variant!=V1 and not model_extract.load(folder,ex):
        raise ValueError("Pro tento rozbor zatím není připravený model budovy.")
    records.write(folder/"interview-version.json",variant)


def files(folder,variant=None):
    variant=check(variant) if variant is not None else current(folder)
    suffix=""
    if variant!=V1:
        ex=records.read(folder/"extraction.json")
        suffix="-v2-"+variant+"-"+model_extract.path(folder,ex).stem[-16:]
    return folder/("answers"+suffix+".json"),folder/("answers-undo"+suffix+".json")


def read(folder,ex,variant=None):
    variant=current(folder) if variant is None else check(variant)
    answers=records.read(files(folder,variant)[0],{})
    cached=model_extract.load(folder,ex)
    if variant==V1:
        form=contract.form(ex["facts"],answers)
    else:
        if not cached:
            raise ValueError("Model budovy pro tento rozbor není k dispozici.")
        ex,answers,form=building.apply(ex,cached,variant,answers)
    form.update(variant=variant,model_available=bool(cached))
    return ex,answers,form


def token(doc,answers=None):
    folder=records.directory(doc.id)
    variant=current(folder)
    if answers is None:
        answers=records.read(files(folder,variant)[0],{})
    ex=records.read(folder/"extraction.json",{})
    parts=[doc.revision,contract.VERSION,answers,ex.get("review_sha")]
    if variant!=V1:
        parts.extend([variant,model_extract.path(folder,ex).name])
    return penb.digest(parts)


def edit(form,answers,edits,confirmation):
    model=form.get("building")
    if not model:
        raise ValueError("Nejprve otevřete model V2.")
    changes=dict(answers.get(building.EDIT,{}))
    groups=set(answers.get(building.SCOPE,[]))
    by_id={r["id"]:r for r in model["elements"]}
    for key,update in edits.items():
        row=by_id.get(key)
        if not row:
            raise ValueError("Prvek není v tomto projektu.")
        if update:
            changes[key]={**changes.get(key,{}),**building.normalize_edit(update)}
        else:
            changes.pop(key,None)
        if not update or {"include","boundary"}.intersection(update):
            groups.discard(row["group"])
    for group,confirmed in confirmation.items():
        if group not in model["coverage"]:
            raise ValueError("Neznámá skupina prvků.")
        if confirmed:
            groups.add(group)
        else:
            groups.discard(group)
    answers[building.EDIT]=changes
    answers[building.SCOPE]=sorted(groups)
