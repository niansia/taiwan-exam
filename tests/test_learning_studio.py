"""Learning studio uses only synthetic, display-safe practice material."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import learning_studio as studio


def item():
    return {"id": "q-a", "subject": "數學A", "skill": "資料比較", "level": 2,
            "prompt": "Test </script><script>alert(1)</script>", "context": "測試",
            "options": ["x", "y", "z"], "key": [3, 2],
            "explanation": "Alternate forms.", "hidden": "PRIVATE_NOTE"}


def bank(it):
    return {"schema": studio.BANK, "title": "甲卷", "items": [it], "notes": "PRIVATE_SOURCE"}


def result():
    return {"schema": studio.RESULTS, "paper": "a"*16, "attempt": "b"*24, "mode": "adaptive",
            "records": [{**item(), "correct": False, "seconds": 16, "error": "運算", "kind": "choice"}],
            "name": "PRIVATE_NAME", "answer": "PRIVATE_TEXT"}


def test_bank_embed_is_data_and_has_no_remote_dependencies():
    data = bank(item())
    html = studio.render(data)
    payload = json.loads(re.search(r'<script id="bank" type="application/json">(.*?)</script>', html)[1])
    assert "PRIVATE" not in html and "innerHTML" not in html and "fetch(" not in html
    assert html.count("</script>") == 3 and payload["items"][0]["prompt"] == item()["prompt"]
    assert payload["items"][0]["key"] == [2, 3]
    assert data["items"][0]["key"] == [3, 2]
    assert "connect-src" not in html and "default-src 'none'" in html
    assert studio.validate_bank(bank(dict(item(), options=[], key=[])))["items"][0]["options"] == []


@pytest.mark.parametrize("bad", [
    {"level": False}, {"level": 2.0}, {"level": 5}, {"key": []}, {"key": [0]}, {"key": [True]},
    {"key": [1, 1]}, {"key": [4]}, {"key": ["2"]}, {"options": ["x", "x", "z"]}, {"skill": "  "},
    {"options": ["x"], "key": [1]}, {"explanation": ""}, {"prompt": None}, {"id": "\0"}
])
def test_malformed_bank_rejected(bad):
    with pytest.raises(ValueError):
        studio.render(bank({**item(), **bad}))


def test_duplicates_and_empty_banks_rejected():
    for multiple in [[], [item(), item()], [{"a": "not a practice item"}]]:
        with pytest.raises(ValueError):
            studio.validate_bank(dict(bank(item()), items=multiple))


def test_record_omits_identity_hints_and_response():
    clean = studio.validate_record(result())
    assert "PRIVATE" not in str(clean)
    assert set(clean["records"][0]) == {"id", "subject", "skill", "level", "kind", "error", "seconds", "correct"}
    assert studio.validate_record(clean) == clean
    raw = result()
    raw["records"][0].update(kind="self", correct=None, level=None, seconds=None)
    assert studio.validate_record(raw)["records"][0]["correct"] is None


@pytest.mark.parametrize("bad", [{"kind": "blank"}, {"correct": 0}, {"correct": "false"}, {"seconds": -4},
                                 {"seconds": 86401}, {"error": "user-name"}, {"kind": "invalid"}])
def test_ambiguous_or_unusable_observations_rejected(bad):
    raw = result()
    raw["records"][0].update(bad)
    with pytest.raises(ValueError):
        studio.validate_record(raw)


def test_qid_and_item_spec_never_pass_to_fixed_paper_export():
    exam = {"metadata": {"subject": "社會"}, "sections": [{"id": "a", "title": "閱讀"}],
            "questions": [{"id": "PRIVATE_ID", "item_spec": {"difficulty": {"label": "中偏難"},
                                                              "domain": "文化", "notes": "PRIVATE"}},
                          {"section_id": "a", "item_spec": {"difficulty": "ungraded"}}]}
    axes = studio.paper_axes(exam)
    assert axes == [{"subject": "社會", "skill": "文化", "level": 3, "id": "1"},
                    {"subject": "社會", "skill": "閱讀", "level": None, "id": "2"}]
    with pytest.raises(ValueError):
        studio.paper_bridge("<body></body>")


def test_cli_preserves_existing_run(tmp_path, monkeypatch):
    dest = tmp_path/"workspace.html"
    monkeypatch.setattr(sys, "argv", ["studio", "--output", str(dest)])
    studio.main()
    assert dest.read_text("utf8") == studio.render()
    dest.write_text("previous", encoding="utf8")
    with pytest.raises(SystemExit):
        studio.main()
    assert dest.read_text("utf8") == "previous"


def test_js_adaptation_and_classroom_selection_bias():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for in-browser analytics test")
    data = json.dumps({"rawBank": bank(item()), "rawRecord": result()}, ensure_ascii=False)
    assertions = r"""
const assert = require("node:assert/strict");
const row = cleanBank(rawBank).items[0], base=cleanRecord(rawRecord);
assert.deepEqual(row.key,[2,3]);
assert.ok(!JSON.stringify(base).includes("PRIVATE"));
for (const field of [{key:[0]},{options:["x","x","x"]},{level:false},{id:""},{options:[]},{key:[3,3]}])
  assert.throws(()=>cleanBank({...rawBank,items:[{...row,...field}]}));
assert.throws(()=>cleanRecord({...base,attempt:"name"}));
assert.throws(()=>cleanRecord({...base,records:[{...base.records[0],kind:"blank"}]}));
const items=[1,2,3,4].map(i=>({...row,id:String(i),level:i}));
assert.notEqual(deckId(items),deckId(items.map(it=>({...it,key:[1]}))));
assert.equal(selectNext(items,[]).level,2);
const miss={...base.records[0],id:"2"};
assert.equal(selectNext(items,[miss]).level,1);
assert.equal(selectNext(items,[{...miss,correct:true}]).level,3);
assert.equal(selectNext(items,items),null);
const prior = {...miss,skill:"閱讀"};
assert.equal(selectNext([{...items[1],skill:"閱讀"},...items.slice(2)],[],3,[prior]).skill,"閱讀");
assert.equal(selectNext([items[0],{...items[0],id:"b",context:"新情境"}],[miss]).id,"1");
assert.equal(selectNext([items[0],{...items[0],id:"b",context:"新情境"},items[1]],[miss]).id,"b");
const request=requestedPractice([miss,{...miss,kind:"self",id:"3"}]);
assert.equal(request.goals[0].level,1);
assert.equal(request.goals[0].self_rated,1);
assert.ok(!JSON.stringify(request).includes("PRIVATE"));
const trials=Array.from({length:20},(_,i)=>({...base,mode:"paper",records:[
  {...miss,id:"a",correct:i<10},{...miss,id:"b",correct:i<10},
  {...miss,id:"c",kind:"blank",correct:null},{...miss,id:"d",kind:"self",correct:true}]}));
const stats=analyzeClass(trials)[0];
assert.equal(stats.correct,20);
assert.equal(stats.total,60);
assert.equal(stats.manual,20);
assert.equal(stats.blank,20);
assert.equal(stats.cells[0].d,1);
assert.equal(stats.cells[3].d,null);
assert.equal(analyzeClass(trials.slice(1))[0].cells[0].d,null);
assert.equal(analyzeClass(trials.map(t=>({...t,mode:"adaptive"})))[0].cells[0].d,null);
assert.equal(analyzeClass(trials.map(t=>({...t,records:[t.records[0]]})))[0].cells[0].d,null);
const partial=[...trials.slice(1),{...trials[0],records:trials[0].records.slice(0,2)}];
assert.equal(analyzeClass(partial)[0].cells[0].d,null);
assert.equal(analyzeClass([...trials,base,{...base,paper:"b".repeat(16)}]).length,3);
assert.throws(()=>analyzeClass([...trials,{...trials[0],records:[{...miss,id:"b",kind:"self"}]}]));
const ties=Array.from({length:20},(_,i)=>({rest:i<10?0:1,y:i%2}));
assert.equal(discrimination(ties),0);
assert.equal(discrimination(ties.reverse()),0);
"""
    subprocess.run([node, "-"], input=studio.CORE + "\nconst {rawBank,rawRecord}=" + data + ";\n" + assertions,
                   text=True, encoding="utf8", check=True, timeout=15)
