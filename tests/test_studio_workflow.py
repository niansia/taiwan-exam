"""Synthetic tests. No test sends tasks to a model or uses school data."""
import http.client
import json
from pathlib import Path
import sys
from threading import Thread
import sqlite3

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import commission as c
import editorial_studio as e
import studio_server as srv
from studio_portal import render


def bank():
    return {"schema":"tw.practice.v1","paper_id":"T1","title":"demo","items":[dict(
        id="t",level=2,subject="數學B",prompt="a",options=["b","c"],key=[1],explanation="NOT FOR BLIND SOLVE",
        source_family="公共議題",skill="辨識",context="test",strategy="COMPARE",alternative="WHY",evidence="HERE")]}


def record():
    return dict(schema="tw.results.v1",attempt="b"*24,paper="a"*16,mode="adaptive",records=[dict(
        id="t",subject="數學B",skill="辨識",level=2,kind="choice",correct=False,seconds=5,error="觀念")])


def test_seven_parallel_pairs_do_not_invent_evidence(tmp_path):
    plans=c.build_suite(tmp_path/'v3',116,'test')
    assert sum(p['units'] for p in plans)==540 and len(plans)==14
    for a,b in zip(plans[::2],plans[1::2]):
        assert a["subject"]==b["subject"] and a["score"]==b["score"] and a["units"]==b["units"]
        assert not set(a["families"]) & set(b["families"])
        for data in (a,b):
            folder=tmp_path/'v3'/data['paper_id']
            assert all(q['band'] is None for q in c.read(folder/'paper-plan.json')['items'])
            assert c.read(folder/'brief.json')['status']=="awaiting-author"
    with pytest.raises(FileExistsError):
        c.build_suite(tmp_path/'v3',116,'repeat')


def test_history_choices_axes_and_direct_mode():
    t=c.brief("數學B",level=4,axes={"運算":1},seed="one",history=[e.profile(bank())])
    assert t['difficulty']['axes']['推理']['level']==4 and t['difficulty']['axes']['運算']['level']==1
    assert not any(o['source_family']=="公共議題" for o in t["materials"])
    old=c.brief("自然",avoid=["野外調查"],seed=2026)
    assert old==c.brief("自然",avoid=["野外調查"],seed=2026)
    assert not any(o['source_family']=="野外調查" for o in old['materials'])
    with pytest.raises(ValueError):
        c.prompt(c.brief("英文",mode="模考"))
    with pytest.raises(ValueError):
        c.brief("數學A",axes={"數學":1})


def test_source_cutoff_and_relation():
    item=dict(id="s",publisher="P",published="2026-01-01",accessed="2026-04-01",
              url="https://example.org/a",fact="A",rights="study",relation="B")
    for invalid in (dict(accessed="2027-01-01"),dict(fact=" "),dict(published="2026-04-20"),dict(url="file:///a")):
        with pytest.raises(ValueError):
            c.sources([{**item,**invalid}],"2026-04-15")
    task=c.brief("數學B",evidence=[item],lock="2026-04-15")
    b=bank()
    with pytest.raises(ValueError):
        c.check(b,task)
    b['items'][0]["source_id"]="s"
    assert not c.check(b,task)['attention']


@pytest.mark.parametrize("field,val",[("key",[True]),("key",[1,1]),("key",[2,1]),("key",[]),
                                      ("options",["abc","ABC"]),("level",True),("prompt","  ")])
def test_not_validated_as_student_data(field,val):
    data=bank()
    data['items'][0][field]=val
    with pytest.raises(ValueError):
        c.check(data)


def test_blind_challenge_omits_author_material_and_reports_conflict():
    calls=[]
    def mock(message):
        calls.append(message)
        if len(calls)==1:
            return bank()
        return {"items":[{"id":"t","key":[len(calls)-1],"reasoning":str(len(calls))}]}
    result=srv.generate(c.brief("數學B"),mock)
    assert len(calls)==3
    assert all(all(x not in prompt for x in ("NOT FOR BLIND","COMPARE","WHY")) for prompt in calls[1:])
    assert "reviewers_disagree" in result["review"]["items"][0]["flags"]
    assert result["review"]["same_model"] and result["review"]["status"]=="advisory"


def test_classroom_store_normalization_and_close(tmp_path):
    path=tmp_path/"work.db"
    db=srv.RoomStore(path)
    room=db.new("班級",bank())["id"]
    data=record()
    data["student"]="DO NOT SAVE"
    data["records"][0]["response"]="DO NOT SAVE"
    db.submit(room,data)
    db.submit(room,data)
    assert db.list()[0]["attempts"]==1
    assert "DO NOT SAVE" not in json.dumps(db.load(room,True))
    assert "DO NOT SAVE" not in path.read_bytes().decode("utf8","ignore")
    assert "strategy" not in db.load(room)["bank"]["items"][0]
    data["records"][0]["level"]=4
    with pytest.raises(ValueError):
        db.submit(room,data)
    db.close(room)
    with pytest.raises(LookupError):
        db.submit(room,record())
    with pytest.raises(LookupError):
        db.load(room)
    assert db.load(room,True)["attempts"]==[record()]


def test_http_teacher_and_student_separation(tmp_path):
    with srv.make_server(tmp_path/"room.db") as web:
        worker=Thread(target=web.serve_forever,daemon=True)
        worker.start()
        auth={"Authorization":"Bearer "+web.teacher.split("=")[1]}
        def request(path,headers=None,payload=None):
            with srv.closing(http.client.HTTPConnection(*web.server_address,timeout=4)) as client:
                client.request("POST","/api/"+path,srv.encode(payload or {}),{"Content-Type":"application/json",**(headers or {})})
                r=client.getresponse()
                return r.status,json.loads(r.read())
        try:
            assert request("rooms")[0]==403
            assert request("rooms",{**auth,"Origin":"https://example.org"})[0]==403
            assert request("rooms",auth)==(200,{"rooms":[],"model":False})
            assert request("generate",auth)[0]==404
            code,r=request("create",auth,{"title":"新班","bank":bank()})
            assert code==200
            assert request("load",payload=r)[0]==200
            assert request("submit",payload={**r,"record":record()})[0]==200
            assert request("results",payload=r)[0]==403
            assert request("results",auth,r)[1]["attempts"]==[record()]
            assert request("close",auth,r)[0]==200
            assert request("load",payload=r)[0]==404
        finally:
            web.shutdown()
            worker.join()


def test_portal_does_not_interpolate_untrusted_bank_text():
    data=bank()
    data["items"][0]["prompt"]="</script><script>alert('x')</script>"
    page=render(data)
    assert data["items"][0]["prompt"] not in page
    assert "connect-src 'none'" in page
    assert "connect-src 'self'" in render(live=True)
    assert "NOT FOR BLIND" not in render()
