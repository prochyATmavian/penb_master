from types import SimpleNamespace
import pytest

from studio import addressing, contract, map_worker, records, review, server
from studio.engine import store
from test_portal import ROOT, auth, client


def row(text, page=1, quality="partial"):
    return dict(value=text, quality=quality, filename="zdroj.pdf", page=page, locator="Tabulka", asset_id="zdroj")


CITY = "Příkladov"
LINE = "Ukázková 672, 37312 Příkladov"
KEY = addressing.KEY
RAW = {KEY: [row(CITY), row(CITY + ".", 2), row("Číslo domu 672.", 3)]}


@pytest.mark.parametrize("number", ["Číslo domu 672.", "č.p. 672", "Č. p. 672", "č. 672", "číslo popisné: 672", "672"])
def test_number_and_municipality_are_joined(number):
    q = addressing.resolve([row(number, 2), row(CITY), row(CITY+".", 4)])
    assert q.text == "Příkladov 672"
    assert [r["page"] for r in q.sources] == [2,1]


@pytest.mark.parametrize("values", [["Číslo domu 672."],["SO 02",CITY],["č.p. 672",CITY,"Jiná Obec"],
                                   ["672",CITY,"673"],["p. č. 672", CITY],["373 12",CITY],["SO 02 – bytový dům"]])
def test_unresolved_fragments_are_not_sent(values):
    assert not addressing.resolve([row(v) for v in values]).text


def test_conflicts_and_explicit_override():
    rows = [row(CITY), row("č. p. 672", quality="conflict")]
    assert not addressing.resolve(rows).text
    override = addressing.resolve(rows, supplied=LINE)
    assert override.text == LINE and not override.sources
    assert addressing.resolve([row("Ukázková 672"),row(CITY)]).text == "Ukázková 672, Příkladov"
    assert addressing.resolve([row(CITY), row(CITY, 2)], title="BD Ukázková 672").text == "Ukázková 672, Příkladov"


def test_rejects_multiple_addresses_parcel_and_orientation_only(monkeypatch):
    address = dict(address=LINE, attributes={"Type":"AdresniMisto"}, score=100)
    hits = [dict(address, attributes={"Type":"ParcelaDefinicniBod"}),dict(address, address="Ukázková 11/672, 37312 Příkladov")]
    monkeypatch.setattr(map_worker.location_search, "search", lambda q: dict(candidates=hits))
    assert not map_worker.address_candidate("Příkladov 672")
    hits.append(address)
    assert map_worker.address_candidate("Příkladov č.p. 672") == address
    hits.append(dict(address, address="Další 672, 37312 Příkladov"))
    assert not map_worker.address_candidate("Příkladov 672")


def test_address_is_preserved_if_geometry_fails(monkeypatch):
    def offline(*args):
        raise TimeoutError()
    original = store.DATA
    monkeypatch.setattr(map_worker, "address_candidate", lambda q: dict(address=LINE, latitude=49, longitude=15))
    monkeypatch.setattr(map_worker.site_context, "download", offline)
    result = map_worker.fetch("Příkladov 672")
    assert result["status"] == "address_only" and result["address"] == LINE and store.DATA == original
    monkeypatch.setattr(map_worker, "address_candidate", offline)
    assert map_worker.fetch("Příkladov 672")["status"] == "unavailable"


def test_initial_analysis_uses_two_sources_and_no_llm_for_address(monkeypatch):
    queries = []
    def lookup(query):
        queries.append(query)
        return dict(address=LINE, building="BU.123", outline_en_m=[[0,0],[1,1],[0,1]])
    monkeypatch.setattr(review, "lookup", lookup)
    doc = SimpleNamespace(id="test", name="Test", evidence=[])
    ex = dict(facts=RAW, pages=[])
    review.run(doc, ex, {}, None, lambda *args: None)
    assert queries == ["Příkladov 672"]
    assert contract.form(ex["facts"], {})["resolved"][KEY] == LINE
    assert [o["page"] for o in ex["facts"][KEY]] == [3,1]
    assert ex["raw_facts"] == RAW


def test_retry_existing_project_without_codex_keeps_answers_and_checks_token(client, monkeypatch):
    auth(client)
    pid = client.post(ROOT, json={"name":"Test"}).json()["id"]
    path = ROOT + "/" + pid
    doc = store.get(pid)
    folder = records.directory(pid)
    records.write(folder/"extraction.json", dict(source_sha=records.source_hash(doc), contract=contract.VERSION,
                  facts=RAW, raw_facts=RAW, map=dict(query="Číslo domu 672.", message="nenalezeno"), pages=[],
                  gaps={KEY:"Dotaz?"}, supplements={KEY:"Neúspěšný dotaz"}))
    records.write(folder/"answers.json", {"cooling.present":"no"})
    job = store.new_job(pid, server.ANALYSIS, doc.revision)
    job["status"] = "complete"
    store.put_job(job)
    calls = []
    def fake(query):
        calls.append(query)
        return dict(address=LINE, building="BU.123", outline_en_m=[[0,0],[1,1],[0,1]])
    monkeypatch.setattr(review, "lookup", fake)
    form = client.get(path).json()["form"]
    assert not next(q for q in form["questions"] if q["key"] == KEY)["basis"]
    payload = dict(revision=doc.revision, token=form["token"])
    res = client.post(path+"/verify-address",json=payload)
    res.raise_for_status()
    assert res.json()["map"]["address"] == LINE
    assert client.post(path+"/verify-address",json=payload).status_code == 409
    updated = client.get(path).json()["form"]
    assert next(q for q in updated["known"] if q["key"]==KEY)["value"]==LINE
    assert records.read(folder/"answers.json") == {"cooling.present":"no"}
    assert calls == ["Příkladov 672"]
    assert len(store.jobs(pid)) == 1
    updated = client.post(path+"/answers",json=dict(revision=doc.revision, token=updated["token"],
                        values={KEY:"Jiná 673, Příkladov"})).json()
    assert updated["map"]["status"] == "changed"
    assert "building" not in updated["map"]
