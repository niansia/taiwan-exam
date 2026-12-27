"""Generate an offline adaptive practice and classroom review workspace.

No authored questions live here. The writer supplies a checked practice bank.
Self-ratings and adaptive exposure cannot stand in for test calibration.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re


BANDS = ("簡單", "中", "中偏難", "難")
TAGS = ("", "觀念", "讀題", "推理", "運算", "時間", "表達")
BANK = "tw.practice.v1"
RESULTS = "tw.results.v1"
MAX_ITEMS = 500


def _text(value, maximum, field):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\0" in value:
        raise ValueError(f"Invalid {field}")
    return value.strip()


def _rows(data, schema, field):
    if not isinstance(data, dict) or data.get("schema") != schema:
        raise ValueError(f"Expected {schema}")
    items = data.get(field)
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise ValueError(f"Expected 1 to {MAX_ITEMS} {field}")
    seen = set()
    for raw in items:
        if not isinstance(raw, dict):
            raise ValueError("Invalid item")
        row = {k: _text(raw.get(k), n, k) for k, n in (("id", 80), ("subject", 32), ("skill", 96))}
        if row["id"] in seen:
            raise ValueError("Duplicate item id")
        seen.add(row["id"])
        level = raw.get("level")
        if not (level is None and schema == RESULTS) and (type(level) is not int or not 1 <= level <= 4):
            raise ValueError("Invalid level")
        row["level"] = level
        yield row, raw


def validate_bank(data):
    """Take only student-visible practice fields from a richer authoring file."""
    items = []
    for row, raw in _rows(data, BANK, "items"):
        for field in ("prompt", "explanation"):
            row[field] = _text(raw.get(field), 24000, field)
        context = raw.get("context", "")
        row["context"] = _text(context, 200, "context") if context else ""
        options, key = raw.get("options"), raw.get("key")
        if (not isinstance(options, list) or len(options) == 1 or len(options) > 12 or
                not isinstance(key, list) or bool(options) != bool(key) or
                any(type(i) is not int or not 1 <= i <= len(options) for i in key) or len(set(key)) != len(key)):
            raise ValueError("Expected one-based choice keys or two empty arrays for self-assessment")
        row["options"] = [_text(opt, 4000, "option") for opt in options]
        if len(set(row["options"])) != len(options):
            raise ValueError("Duplicate option")
        row["key"] = sorted(key)
        items.append(row)
    result = {"schema": BANK, "title": _text(data.get("title"), 150, "title"), "items": items}
    if len(json.dumps(result, ensure_ascii=False).encode()) > 4 * 1024**2:
        raise ValueError("Practice deck is too large")
    return result


def validate_record(data):
    """Normalize a deidentified export. Never retain raw replies, text or metadata."""
    rows = []
    for row, raw in _rows(data, RESULTS, "records"):
        kind, correct, seconds, error = (raw.get(k) for k in ("kind", "correct", "seconds", "error"))
        if (kind not in ("choice", "self", "blank") or
                not (type(correct) is bool or correct is None) or
                (kind == "choice" and correct is None) or (kind == "blank" and correct is not None) or
                (seconds is not None and (type(seconds) is not int or not 0 <= seconds <= 86400)) or
                error not in TAGS):
            raise ValueError("Invalid outcome")
        rows.append(dict(row, kind=kind, correct=correct, seconds=seconds, error=error))
    paper = _text(data.get("paper"), 64, "paper")
    attempt = _text(data.get("attempt"), 24, "attempt")
    if (not re.fullmatch(r"[a-f0-9]{16,64}", paper) or not re.fullmatch(r"[a-f0-9]{24}", attempt)
            or data.get("mode") not in ("paper", "adaptive")):
        raise ValueError("Invalid record header")
    return dict(schema=RESULTS, paper=paper, attempt=attempt, mode=data["mode"], records=rows)


def paper_axes(exam):
    """Use a short curricular label, never item specifications or narrative notes."""
    subject = _text(exam["metadata"]["subject"], 32, "subject")
    sections = {s["id"]: s.get("title") for s in exam.get("sections", [])}
    axes = []
    for i, q in enumerate(exam["questions"], 1):
        spec = q.get("item_spec") or {}
        difficulty = spec.get("difficulty") or {}
        label = difficulty.get("label") if isinstance(difficulty, dict) else None
        candidates = (q.get("learning_skill"), spec.get("topic_family"), spec.get("domain"),
                      sections.get(q.get("section_id")))
        skill = next((s.strip() for s in candidates if isinstance(s, str) and s.strip() and len(s) <= 96), subject)
        axes.append({"subject": subject, "skill": skill, "id": str(i),
                     "level": BANDS.index(label) + 1 if label in BANDS else None})
    return axes


def paper_bridge(template):
    """Install the learner export in the opt-in, answer-bearing companion only."""
    anchor = '<button class="border" id="download" hidden>下載紀錄</button>'
    init = '$("download").hidden = !done;'
    if any(template.count(marker) != 1 for marker in (anchor, init, "</body>")):
        raise ValueError("Cannot identify practice integration points")
    return (template.replace(anchor, anchor + '\n<button class="border" id="diagnosis" hidden>下載去識別診斷</button>')
            .replace(init, init + '\n  $("diagnosis").hidden = !done || session.round !== 1;')
            .replace("</body>", "<script>\n{\n" + DOWNLOAD + BRIDGE + "\n}\n</script>\n</body>"))


DOWNLOAD = r"""
function attemptId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), v=>v.toString(16).padStart(2,"0")).join("");
}
function downloadJson(name, data) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
  a.download = name+".json";
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
function offerRecord(record) {
  downloadJson("Taiwan-Exam-"+record.attempt.slice(0,8),record);
  window.dispatchEvent(new CustomEvent("tw-practice-export",{detail:record}));
}
"""

BRIDGE = r"""
$("diagnosis").onclick = () => {
  if (!session.submitted || session.round!==1) return;
  ask("下載去識別診斷","提供學習工作室或班級分析使用。只保留本輪隨機代碼、卷別、題序、學習項目、難度與核對結果。未作答及待自行核對的題目會分列。","下載 JSON",()=>{
    session.attempt ||= attemptId();
    save();
    const records = paper.axes.map((axis,i)=>{
      const r=result(i);
      return {...axis,kind:r==="manual"?"self":r==="blank"?"blank":"choice",
        correct:r==="manual"||r==="blank"?null:r==="right",seconds:null,error:""};
    });
    offerRecord({schema:"tw.results.v1",paper:paper.id,attempt:session.attempt,mode:"paper",records});
  });
};
"""


def render(bank=None):
    deck = validate_bank(bank) if bank is not None else None
    encoded = json.dumps(deck, ensure_ascii=False, separators=(",", ":"))
    escaped = encoded.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    return (HTML + '<script id="bank" type="application/json">' + escaped +
            '</script>\n<script id="learning-logic">\n"use strict";\n' + CORE + DOWNLOAD +
            '</script>\n<script>\n"use strict";\n' + UI + "</script>\n</body></html>")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bank", type=Path, help="Optional checked tw.practice.v1 JSON")
    p.add_argument("--output", type=Path, required=True, help="New offline HTML path")
    args = p.parse_args()
    try:
        bank = None
        if args.bank:
            if args.bank.stat().st_size > 4 * 1024**2:
                raise ValueError("Maximum input size is 4 MiB")
            bank = json.loads(args.bank.read_text(encoding="utf-8-sig"))
        html = render(bank)
        with args.output.open("x", encoding="utf-8", newline="\n") as f:
            f.write(html)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(json.dumps({"path": str(args.output), "items": len(bank["items"]) if bank else 0,
                      "contains_answers": bool(bank), "scope": "practice-only"}, ensure_ascii=False))

CORE = r"""
const levels=["未分級","簡單","中","中偏難","難"];
const causes=["","觀念","讀題","推理","運算","時間","表達"];
function need(ok,msg="請檢查檔案格式。"){if(!ok)throw new Error(msg)}
function field(s,len){
  need(typeof s==="string" && s.trim() && !s.includes("\0") && [...s].length<=len,"請檢查文字和欄位長度。");
  return s.trim();
}
function rows(list,normalize,isRecord=false) {
  need(Array.isArray(list) && list.length>0 && list.length<=500,"每份檔案需有 1 至 500 題。");
  const seen=new Set();
  return list.map(raw=>{
    need(raw);
    const id=field(raw.id,80), level=raw.level;
    need(!seen.has(id),"題號重複。"); seen.add(id);
    need((isRecord&&level===null)||(Number.isInteger(level)&&level>=1&&level<=4),"難度需填 1 至 4。");
    return {id,subject:field(raw.subject,32),skill:field(raw.skill,96),level,...normalize(raw)};
  });
}
function cleanBank(raw) {
  need(raw?.schema==="tw.practice.v1","請載入 tw.practice.v1 練習題組。");
  const items=rows(raw.items,row=>{
    const {options,key}=row;
    need(Array.isArray(options) && Array.isArray(key) && options.length!==1 && options.length<=12
      && !!options.length===!!key.length && new Set(key).size===key.length
      && key.every(k=>Number.isInteger(k)&&k>=1&&k<=options.length),"選項與解答不一致，答案請從 1 起算。");
    const normalized=options.map(t=>field(t,4000));
    need(new Set(normalized).size===options.length,"選項重複。");
    return {prompt:field(row.prompt,24000),explanation:field(row.explanation,24000),
      context:row.context?field(row.context,200):"",options:normalized,key:[...key].sort((a,b)=>a-b)};
  });
  return {schema:raw.schema,title:field(raw.title,150),items};
}
function cleanRecord(raw) {
  need(raw?.schema==="tw.results.v1","請選擇 tw.results.v1 診斷檔。");
  const {schema,attempt,paper,mode}=raw;
  need(typeof attempt==="string" && /^[a-f0-9]{24}$/.test(attempt)
    && typeof paper==="string" && /^[a-f0-9]{16,64}$/.test(paper) && ["adaptive","paper"].includes(mode));
  const records=rows(raw.records,({kind,correct,seconds,error})=>{
    need(["choice","blank","self"].includes(kind) && causes.includes(error)
      && (seconds===null || Number.isInteger(seconds) && seconds>=0 && seconds<=86400)
      && (typeof correct==="boolean" || correct===null)
      && (kind!=="choice" || correct!==null) && (kind!=="blank" || correct===null));
    return {kind,correct,seconds,error};
  },true);
  return {schema,paper,attempt,mode,records};
}
function deckId(items) {
  // Local grouping only, not authentication. Include the prompt, options and key.
  const text=JSON.stringify(items);
  let a=2166136261,b=5381;
  for(let i=0; i<text.length; i++){
    const c=text.charCodeAt(i);
    a=Math.imul(a^c,16777619);
    b=Math.imul(b,33)^c;
  }
  return [a,b].map(n=>(n>>>0).toString(16).padStart(8,"0")).join("");
}
function groupBy(list,key) {
  const groups=new Map();
  for(const x of list){
    const k=key(x);
    if(!groups.has(k))groups.set(k,[]);
    groups.get(k).push(x);
  }
  return groups;
}
const axis=r=>JSON.stringify([r.subject,r.skill]);
const clamp=n=>Math.min(4,Math.max(1,n));
const pct=(num,den)=>den?Math.round(num/den*100)+"%":"—";
function performanceFor(log) {
  return Array.from(groupBy(log,axis).values(),list=>{
    const {subject,skill}=list[0];
    const marked=list.filter(r=>r.correct!==null);
    const right=marked.filter(r=>r.correct).length, n=marked.length;
    const recent=marked.slice(-3), misses=recent.filter(r=>!r.correct).length;
    const errors=[...groupBy(list.filter(r=>r.error),r=>r.error)].sort((a,b)=>b[1].length-a[1].length);
    const last=marked.at(-1);
    const level=last?clamp((last.level||2)+(last.correct?1:-1)):2;
    const note=!n?"待核對":misses>=2?"先補基礎":misses?"換情境再試":n<3?"再收集作答":"可增加挑戰";
    return {subject,skill,right,n,level,note,error:errors[0]?.[0]||"",misses,
      self:marked.filter(r=>r.kind==="self").length,blank:list.filter(r=>r.kind==="blank").length};
  }).sort((a,b)=>b.misses-a.misses || a.n-b.n);
}
function selectNext(items,history,start=2,previous=[]) {
  // Prefer an unseen transfer item. Ease off after a miss, never infer a cause from a bare wrong answer.
  const used=new Set(history.map(r=>r.id));
  const open=items.filter(q=>!used.has(q.id));
  if(!open.length)return null;
  const recent=history.at(-1);
  const skills=performanceFor([...previous,...history]);
  const prior=skills.find(r=>r.misses && open.some(q=>axis(q)===axis(r)));
  const target=recent && recent.correct===false ? recent : prior;
  const same=target?open.filter(q=>axis(q)===axis(target)):[];
  const available=same.length?same:open;
  const assessed=new Map(skills.map(r=>[axis(r),r]));
  const priorQ=items.find(q=>q.id===recent?.id);
  const goal=recent?clamp(recent.level+(recent.correct?1:-1)):prior?.level||start;
  function score(q){
    const track=assessed.get(axis(q));
    const desired=recent && axis(q)===axis(recent)?goal:track?.level||goal;
    const repetition=priorQ?.context && q.context===priorQ.context ? 1 : 0;
    return 4*Math.abs(q.level-desired)+repetition;
  }
  return available.reduce((best,q)=>score(q)<score(best)?q:best);
}
function requestedPractice(log) {
  const goals=performanceFor(log).slice(0,6).map(k=>({subject:k.subject,skill:k.skill,
    level:k.level,focus:k.note,reported_error:k.error,checked:k.n,self_rated:k.self}));
  return {schema:"tw.next.v1",goals,
    request:"請為優先能力另出原創遷移題。改用不同素材、呈現方式與解法，先驗算，再交付 tw.practice.v1 的 JSON。保留 subject 和 skill，請勿照搬原題。自評與低樣本不推算正式級分。"};
}
function discrimination(pairs) {
  // Difference of upper and lower 27% by other-choice score. Fractional weight at ties.
  if(pairs.length<20)return null;
  const counted=groupBy(pairs,p=>p.rest);
  if(counted.size<2)return null;
  const ordered=[...counted].sort((a,b)=>a[0]-b[0]).map(t=>t[1]);
  const k=Math.floor(pairs.length*.27);
  const tail=groups=>{
    let left=k,total=0;
    for(const g of groups){
      const take=Math.min(g.length,left);
      total+=take*g.filter(p=>p.y).length/g.length;
      left-=take;
      if(!left)break;
    }
    return total/k;
  };
  return tail([...ordered].reverse())-tail(ordered);
}
function analyzeClass(attempts){
  // Never pool across books or count self-rated texts as correct answers.
  const groups=groupBy(attempts,r=>r.mode+":"+r.paper);
  return Array.from(groups.values(),tests=>{
    const {paper,mode}=tests[0];
    const entries=new Map(),seen=new Map();
    let correct=0,total=0,blank=0,manual=0;
    for(const t of tests){
      const score=t.records.filter(r=>r.kind==="choice"&&r.correct).length;
      for(const r of t.records){
        const sig=JSON.stringify([r.subject,r.skill,r.level,r.kind==="self"]);
        need(!seen.has(r.id)||seen.get(r.id)===sig,"同卷的題目標記不一致。");
        seen.set(r.id,sig);
        if(!entries.has(r.id))entries.set(r.id,{id:r.id,skill:r.skill,subject:r.subject,blank:0,manual:0,pairs:[]});
        const cell=entries.get(r.id);
        if(r.kind==="self"){manual++;cell.manual++;continue}
        const y=Number(r.correct===true);
        if(r.kind==="blank"){blank++;cell.blank++}
        total++;correct+=y;cell.pairs.push({rest:score-y,y});
      }
    }
    const full=mode==="paper" && tests.every(r=>r.records.length===entries.size);
    const cells=[...entries.values()].map(({pairs,...cell})=>({...cell,n:pairs.length,right:pairs.filter(p=>p.y).length,
      d:full?discrimination(pairs):null}));
    return {paper,mode,cells,full,count:tests.length,correct,total,blank,manual};
  });
}
"""

HTML = r"""<!doctype html>
<html lang="zh-Hant-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>學習工作室 · Taiwan Exam</title>
<style>
:root{--ink:#163634;--teal:#09675e;--tint:#e2f2eb;--muted:#526b67;--rule:#d8e0db;--warm:#99402c;--paper:#f6f6f1;color:var(--ink);background:var(--paper);font:16px/1.65 "Segoe UI","PingFang TC","Microsoft JhengHei",sans-serif}
*{box-sizing:border-box}
[hidden]{display:none!important}
h1,h2,h3,p,body,ol{margin:0}
body{overflow-wrap:anywhere}
main,.top{width:min(1120px,100% - 64px);margin:auto}
header{background:#fff;border-bottom:1px solid var(--rule)}
.top,.flex,nav,.brand,.row{display:flex;align-items:center;gap:12px}
.top,.row{justify-content:space-between}
.flex,.row{flex-wrap:wrap}
.brand{font:bold italic 23px Georgia,serif;letter-spacing:-.045em;color:var(--teal);white-space:nowrap}
.brand svg{width:32px;height:34px}
main{padding:36px 0 30px}
h1{font:700 clamp(25px,3.2vw,36px)/1.35 Georgia,"Noto Serif TC","PMingLiU",serif;letter-spacing:.025em}
h2{font-size:20px;line-height:1.45}
h3{font-size:16px}
button,textarea,select,input{font:inherit;color:inherit;border-radius:9px;border:1px solid #becdc7;background:white;min-width:0}
button,select,input{font-size:15px;min-height:43px;padding:8px 14px;max-width:100%}
button{cursor:pointer;font-weight:600}
button:hover,button[aria-pressed=true]{border-color:var(--teal);color:var(--teal);background:var(--tint)}
button:disabled{opacity:.45;cursor:default}
button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid #c06b36;outline-offset:3px}
textarea,select{width:100%}
textarea{display:block;min-height:150px;padding:16px;resize:vertical;margin:14px 0}
.primary,.primary:hover{color:#fff;background:var(--teal);border-color:var(--teal);padding-inline:20px}
.primary:hover{background:var(--ink)}
nav{gap:20px}
nav button{font-weight:500;min-height:70px;color:var(--muted);padding:12px 6px;border:0;border-bottom:3px solid transparent;border-radius:0}
nav button[aria-pressed=true]{border-color:var(--teal);background:white;font-weight:700}
small,.hint,label{color:var(--muted);font-size:14px}
label{display:block}
.kicker{font-size:12px;font-weight:700;color:var(--teal);letter-spacing:.13em;text-transform:uppercase}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(275px,318px);gap:22px;align-items:start;margin-top:24px}
.stack{display:grid;gap:18px;min-width:0}
.panel{min-width:0;border-radius:17px;background:white;border:1px solid var(--rule);padding:24px}
.panel>:not(:first-child),label select,label input{margin-top:13px}
.panel label input,.panel label select{display:block;width:100%;margin-top:5px}
.deck{padding:clamp(19px,3vw,36px)}
.side{background:var(--ink);color:white;border:0}
.side .hint,.side .kicker{color:#cee9df}
.side strong{font:normal 38px Georgia,serif;line-height:1.1}
progress{display:block;width:100%;height:7px;overflow:hidden;border-radius:8px;border:0;appearance:none;background:#dde9e4;accent-color:#62c3a1}
progress::-webkit-progress-bar{background:inherit}
progress::-webkit-progress-value{background:var(--teal)}
.side progress{background:#3c5d58}
.side progress::-webkit-progress-value{background:#80d7b9}
.prompt{font-size:clamp(17px,1.55vw,20px);line-height:1.95;white-space:pre-wrap}
.chip{background:var(--tint);color:var(--teal);padding:4px 11px;border-radius:99px;font-size:14px;font-weight:700}
#answers{display:grid;gap:10px;margin:22px 0}
.answer{display:grid;grid-template-columns:32px minmax(0,1fr);align-items:center;gap:12px;text-align:left;white-space:pre-wrap;font-weight:500;width:100%;font-size:16px;padding:13px}
.answer b{display:grid;place-items:center;width:32px;height:32px;background:#eef2ed;border-radius:50%}
.answer[aria-pressed=true] b,.answer.key b{color:white;background:var(--teal)}
.answer.key{border-color:var(--teal);background:var(--tint)}
.answer:disabled{opacity:1}
.answer.wrong{background:#fff0e6;color:var(--warm);border-color:#c88b74}
#feedback{border-top:1px solid var(--rule);padding-top:22px}
#reason{white-space:pre-wrap}
#feedback>*,#errorLabel{margin-bottom:14px}
#notice{padding:12px 17px;background:#fceadf;color:#772f24;border-left:4px solid var(--warm);margin-bottom:20px}
.rule{border-top:1px solid var(--rule);padding-top:14px}
.metric{font-size:29px;font-variant-numeric:tabular-nums;font-weight:600}
table{width:100%;border-collapse:collapse;text-align:left;font-size:15px;font-variant-numeric:tabular-nums}
th,td{padding:12px 9px;border-bottom:1px solid var(--rule);vertical-align:top}
th{font-size:14px;color:var(--muted);white-space:nowrap}
.scroll{overflow:auto}
td:first-child{min-width:120px}
td:not(:first-child){min-width:70px}
td progress{width:96px;margin-top:7px}
#intro{position:relative;overflow:hidden;min-height:285px}
#intro svg{width:112px;height:76px;display:block}
#intro .prompt{max-width:490px}
#reserve{margin-top:18px}
.foot{border-top:1px solid var(--rule);margin-top:30px;padding-top:16px}
.foot span,.foot button{font-size:13px}
@media(max-width:790px){
  main,.top{width:calc(100% - 28px)}
  .top{align-items:stretch;flex-direction:column;gap:8px;padding-top:14px}
  .brand{font-size:21px}
  nav{gap:6px;justify-content:space-around}
  nav button{flex:1;min-height:45px;padding:8px 0;font-size:14px}
  main{padding-top:22px}
  .grid{grid-template-columns:minmax(0,1fr);gap:16px;margin-top:18px}
  .panel{padding:18px}
  .panel .flex button{flex:1}
  button,select,input,.answer{font-size:16px}
  #ask{flex-direction:column;align-items:stretch}
  .answer{gap:9px;padding:9px}
  .row,.flex{gap:8px}
}
@media(max-width:660px){
  table,tbody{display:block}
  thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
  tbody tr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 18px;border-bottom:1px solid var(--rule);padding:14px 0}
  tbody tr:last-child{border-bottom:0}
  td:first-child,td:not(:first-child){min-width:0;border:0;padding:0}
  td:first-child{grid-column:1/-1;font-weight:700}
  td:not(:first-child)::before{content:attr(data-label);display:block;color:var(--muted);font-size:13px}
  td progress{max-width:100%;margin-top:3px}
}
</style>
</head>
<body>
<header><div class="top">
<div class="brand"><svg viewBox="0 0 38 38" fill="none" aria-hidden="true"><path d="M2 7Q11 4 19 11Q26 4 36 7V30Q26 27 19 34Q11 27 2 30Z M19 11V34" stroke="currentColor" stroke-width="2.5"/><path d="M24 17L27 20L33 13" stroke="#b45d32" stroke-width="2.7"/></svg>Taiwan Exam</div>
<nav aria-label="工作區"><button id="studyTab" aria-pressed="true">適性練習</button><button id="statsTab" aria-pressed="false">學習診斷</button><button id="teacherTab" aria-pressed="false">班級分析</button></nav>
</div></header>
<main>
<p id="notice" role="status" hidden></p>
<div id="study">
<div class="row"><div><p class="kicker">01　／　適性練習</p><h1 id="title">開始一輪練習</h1></div><button id="loadBank">載入練習題組</button></div>
<div class="grid">
<section class="panel deck" aria-label="本輪練習">
<div id="intro">
<svg viewBox="0 0 140 90" fill="none" aria-hidden="true"><ellipse cx="73" cy="77" rx="64" ry="9" fill="#e5eee8"/><path d="M17 12L87 21L83 80L13 71Z" fill="#c7e4d9" stroke="#09675e" stroke-width="2"/><path d="M32 16L105 4L114 68L41 80Z" fill="white" stroke="#09675e" stroke-width="2"/><path d="M46 32L92 24M48 43L89 36M50 55L76 50" stroke="#09675e" stroke-width="3"/><circle cx="108" cy="56" r="21" fill="#fbece2" stroke="#99402c" stroke-width="2"/><path d="M100 56L106 62L118 48" stroke="#99402c" stroke-width="3"/></svg>
<h2 id="introTitle">用下一題，練會同一個觀念。</h2>
<p class="prompt" id="introText">向 Taiwan Exam 要一份 tw.practice.v1 格式的題組，再載入 JSON 檔。這裡也能分析已交卷的診斷檔。</p>
<button class="primary" id="introButton">選擇題組檔案</button>
</div>
<div id="exercise" hidden>
<div class="row"><span class="kicker" id="step"></span><span class="chip" id="level"></span></div>
<h2 id="topic" style="margin:18px 0 10px"></h2>
<div class="prompt" id="prompt" tabindex="-1"></div>
<div id="answers"></div>
<label id="responseLabel">寫下你的推理或解答<textarea id="response" rows="5" maxlength="25000"></textarea></label>
<div class="row" id="ask"><span id="type" class="hint"></span><button id="check" class="primary">核對答案</button></div>
<div id="feedback" aria-live="polite" hidden>
<h2 id="verdict"></h2><p id="reason"></p>
<div class="flex" id="rate"><button id="again">仍需練習</button><button class="primary" id="mastered">符合規準</button></div>
<label id="errorLabel">這一題卡在哪裡？<select id="error"></select></label>
<div class="row"><span class="hint" id="adapt"></span><button class="primary" id="next">下一題</button></div>
</div></div></section>
<aside class="stack">
<div class="panel side"><p class="kicker">本輪進度</p><div class="row"><div><strong id="count">0</strong> <span id="total"></span></div><span class="hint" id="fraction"></span></div>
<progress id="progress" max="1" value="0" aria-label="練習進度"></progress>
<p id="direction" class="hint">答對後挑戰較高難度，答錯後先補足基礎。從題組選出未練過的題目。</p>
</div>
<div class="panel" id="settings"><h2>練習設定</h2>
<label>科目<select id="subject"></select></label><label>起始難度<select id="start"></select></label>
<p class="hint">每題核對一次。更改設定或重來會清除這一輪作答。</p>
<div class="flex"><button id="restart">重新練習</button><button id="diagnose">查看診斷</button></div>
</div>
<p id="saveStatus" class="hint" aria-live="polite"></p>
</aside></div></div>
<section id="stats" hidden>
<p class="kicker">02　／　學習診斷</p>
<div class="row"><h1>下一步練什麼？</h1><button id="loadPrevious">載入先前診斷</button></div>
<div class="grid">
<div class="panel"><h2>按學習項目整理</h2>
<p class="hint" id="prior"></p>
<div class="scroll" id="personal"></div>
<p class="hint">最近三筆已核對作答中，錯兩題以上優先補強。自評另列，未答不列入個人命中率。作答表現只供安排下一輪，不換算級分。</p>
<button id="forgetPrevious">移除先前診斷</button>
</div>
<aside class="stack">
<div class="panel"><h2>請 AI 再出一組</h2><p id="goal"></p>
<p class="hint">下載需求檔，交給 Taiwan Exam 設計不同情境的新題，再回到適性練習載入新題組。</p>
<button id="commission" class="primary">下載命題需求</button></div>
<div class="panel"><h2>本輪去識別紀錄</h2><p class="hint">只含隨機輪次、卷別、題號、學習項目、難度、核對結果、秒數和自選錯因。分享前請先檢查標記是否含個資。</p>
<button id="report">下載去識別診斷</button></div>
</aside></div>
<div class="panel" id="reserve"><h2>本輪回顧</h2><div class="scroll" id="reviewRows"></div></div>
</section>
<section id="teacher" hidden>
<div class="row"><div><p class="kicker">03　／　班級分析</p><h1>一起找出需要重教的題目</h1></div><button id="loadClass" class="primary">匯入班級紀錄</button></div>
<div class="grid">
<div class="stack" id="summaries"></div>
<aside class="stack">
<div class="panel"><h2>我的班級</h2><label>查看班級<select id="room"></select></label>
<label>新增班級<input maxlength="40" id="newRoom" placeholder="例如　高三甲班"></label>
<div class="flex"><button id="create">建立</button><button id="delete">移除班級</button></div>
<p class="hint">可一次選取多份診斷，重複輪次只計一次。班級資料僅保留在本分頁，關閉前請下載備份。</p>
<button id="backup">下載班級備份</button></div>
<div class="panel"><h2>如何解讀</h2><p class="hint">固定試卷的答對率含未答，排除自行核對。鑑別差以其餘選擇題的答對數分組，比較高低各 27% 的答對率。</p>
<p class="hint">同卷未達 20 份、缺題、分數無變化或適性選題時不列鑑別差。輪次不等於人數，資料非隨機採樣，不當作正式校準。</p></div>
</aside></div>
</section>
<div class="foot row hint"><span>含參考答案，僅供練習。作答與班級資料預設留在此瀏覽器。</span><button id="clear">清除本機練習紀錄</button></div>
<input hidden type="file" id="picker" accept=".json,application/json">
<noscript>請啟用 JavaScript，或直接使用紙本試題。</noscript>
</main>
"""

UI = r"""
(()=>{
const $=id=>document.getElementById(id);
const el=(tag,text,cls)=>{
  const item=document.createElement(tag);
  if(text!==undefined)item.textContent=text;
  if(cls)item.className=cls;
  return item;
};
function tell(text=""){
  $("notice").hidden=!text;
  $("notice").textContent=text;
  if(text)$("notice").scrollIntoView({block:"nearest"});
}
function show(id){
  tell();
  for(const section of ["study","stats","teacher"]){
    $(section).hidden=id!==section;
    $(section+"Tab").setAttribute("aria-pressed",String(id===section));
  }
  if(id==="stats")diagnose();
  if(id==="teacher")showRoom();
  clock();
  window.scrollTo(0,0);
}
for(const section of ["study","stats","teacher"])$(section+"Tab").onclick=()=>show(section);
function pick(multiple,callback){
  const picker=$("picker");
  picker.multiple=multiple;picker.value="";
  picker.onchange=async()=>{
    try{
      const files=[...picker.files];
      need(files.length && files.length<=300 && files.reduce((s,f)=>s+f.size,0)<=16*1024*1024,"一次最多 300 份，共 16 MiB。");
      const data=await Promise.all(files.map(async file=>{
        need(file.size<=4*1024*1024 || multiple,"單份題組上限為 4 MiB。");
        try{return JSON.parse(await file.text())}catch{throw Error("無法讀取 JSON，請檢查內容。")}
      }));
      tell();
      callback(multiple?data:data[0]);
    }catch(error){tell(error.message)}
  };
  picker.click();
}
function choices(id,options,selected){
  $(id).replaceChildren(...options.map(([label,value])=>new Option(label,value)));
  $(id).value=String(selected);
}
const prefix="taiwan-exam:studio:v1:";
let bank=null,paper=null,state=null,baseline=null,elapsedSince=null;
function initial(subject="",start=2){
  return {subject,start,attempt:attemptId(),log:[],active:null,answer:[],text:"",shown:false,elapsed:0};
}
function available(){
  return bank?bank.items.filter(q=>!state.subject || state.subject===q.subject):[];
}
function log(){return state?.log||[]}
function prior(){
  return !baseline || baseline.attempt===state?.attempt ? []:baseline.records;
}
function current(){return bank?.items.find(q=>q.id===state?.active)}
function rated(){return !!state?.shown && log().at(-1)?.id===state.active}
function persist(){
  if(!bank)return;
  try{
    localStorage.setItem(prefix+paper,JSON.stringify(state));
    $("saveStatus").textContent="已存於此瀏覽器。重新開啟同一組題目即可續作。";
  }catch{$("saveStatus").textContent="無法儲存，關閉分頁會遺失作答。"}
}
function clock(){
  if(elapsedSince!==null && state)state.elapsed=Math.min(86400000,state.elapsed+Math.max(0,Date.now()-elapsedSince));
  elapsedSince=state?.active && !state.shown && !$("study").hidden && !document.hidden?Date.now():null;
}
document.addEventListener("visibilitychange",()=>{clock();persist()});
window.addEventListener("pagehide",()=>{clock();persist()});
function restore(){
  try{
    const saved=JSON.parse(localStorage.getItem(prefix+paper));
    if(!saved)return initial();
    const pool=bank.items.filter(x=>!saved.subject||x.subject===saved.subject);
    need(pool.length && Number.isInteger(saved.start) && levels[saved.start] && saved.start>0);
    need(/^[a-f0-9]{24}$/.test(saved.attempt) && typeof saved.subject==="string" && typeof saved.shown==="boolean");
    need(typeof saved.text==="string" && Number.isFinite(saved.elapsed) && Array.isArray(saved.answer) && Array.isArray(saved.log));
    const q=pool.find(x=>x.id===saved.active);
    need(!saved.active || q);
    if(saved.log.length){
      saved.log=cleanRecord({schema:"tw.results.v1",paper,mode:"adaptive",attempt:saved.attempt,records:saved.log}).records;
      need(saved.log.every(r=>pool.some(x=>x.id===r.id && axis(r)===axis(x) && x.level===r.level)));
    }
    if(saved.shown)need(q && (!q.key.length || saved.log.at(-1)?.id===q.id));
    return saved;
  }catch{return initial()}
}
function next(){
  const q=selectNext(available(),log(),state.start,prior());
  Object.assign(state,{active:q?.id||null,answer:[],text:"",shown:false,elapsed:0});
  elapsedSince=null;clock();persist();draw();
}
function load(raw){
  const checked=cleanBank(raw);
  clock();persist();
  bank=checked;paper=deckId(checked.items);state=restore();elapsedSince=null;
  choices("subject",[["全部科目",""],...[...new Set(bank.items.map(q=>q.subject))].map(s=>[s,s])],state.subject);
  choices("start",levels.slice(1).map((l,i)=>[l,i+1]),state.start);
  show("study");
  if(!state.active)next();else draw();
  return true;
}
window.twLoadBank=load;
$("loadBank").onclick=()=>pick(false,load);
$("diagnose").onclick=()=>show("stats");
function restart(){
  if((log().length||state.answer.length||state.text) && !confirm("要清除本輪作答並開始新的練習嗎？")){
    $("subject").value=state.subject;$("start").value=state.start;return;
  }
  state=initial($("subject").value,Number($("start").value));next();
}
$("subject").onchange=$("start").onchange=$("restart").onclick=restart;
$("clear").onclick=()=>{
  if(!confirm("清除這個網站或檔案下所有學習工作室的練習紀錄與已載入的個人診斷？班級資料請在班級分析另行移除。"))return;
  let failed=false;
  try{
    for(let i=localStorage.length-1;i>=0;i--){
      const key=localStorage.key(i);
      if(key?.startsWith(prefix))localStorage.removeItem(key);
    }
  }catch{failed=true}
  baseline=null;
  if(bank){
    state=initial();$("subject").value="";$("start").value="2";
    state.active=selectNext(available(),[],2)?.id||null;elapsedSince=null;
    $("saveStatus").textContent="本機紀錄已清除。";
    draw();
  }
  show("study");
  if(failed)tell("此瀏覽器無法存取儲存空間，請檢查網站設定。");
};
function paintOptions(q){
  $("answers").replaceChildren();
  q.options.forEach((text,index)=>{
    const n=index+1, b=el("button",undefined,"answer");
    const selected=state.answer.includes(n);
    b.append(el("b",String.fromCharCode(65+index)),el("span",text));
    b.setAttribute("aria-pressed",String(selected));
    if(state.shown){
      b.disabled=true;
      if(q.key.includes(n))b.classList.add("key");
      else if(selected)b.classList.add("wrong");
    }
    b.onclick=()=>{
      if(state.shown)return;
      if(selected)state.answer=state.answer.filter(a=>a!==n);
      else if(q.key.length>1)state.answer.push(n);
      else state.answer=[n];
      persist();
      for(const [i,button] of [...$("answers").children].entries())
        button.setAttribute("aria-pressed",String(state.answer.includes(i+1)));
      $("check").disabled=!state.answer.length;
    };
    $("answers").append(b);
  });
}
function draw(){
  const seen=log().length,q=current(),size=available().length;
  $("title").textContent=bank?.title||"開始一輪練習";
  $("exercise").hidden=!q;$("intro").hidden=!!q;$("settings").hidden=!bank;
  $("count").textContent=seen;
  $("total").textContent=size?"／ "+size+" 題":"";
  $("progress").max=size||1;$("progress").value=seen;
  $("fraction").textContent=seen?"符合 "+log().filter(r=>r.correct).length+" 題":"";
  $("direction").textContent="核對後依結果挑下一題，優先補強剛答錯的能力。缺少對應難度時，改用最接近的未答題。";
  if(!q){
    if(bank){
      $("introTitle").textContent="本輪已完成";
      $("introText").textContent="題組中已無未答題。看診斷、下載下一輪命題需求，或在練習設定重新開始。";
      $("introButton").textContent="查看診斷";
    }
    $("introButton").onclick=()=>bank?show("stats"):$("loadBank").click();
    return;
  }
  $("step").textContent="第 "+String(seen+(rated()?0:1)).padStart(2,"0")+" 題　／　"+q.subject;
  $("topic").textContent=q.skill;
  $("level").textContent=levels[q.level];
  $("prompt").textContent=q.prompt;
  $("type").textContent=q.key.length?(q.key.length===1?"單選，請選出一項":"多選，須全部相符"):"寫完再展開評分規準，自行核對";
  $("check").textContent=q.key.length?"核對答案":"查看規準";
  $("check").disabled=q.key.length?!state.answer.length:!state.text.trim();
  $("ask").hidden=state.shown;
  $("responseLabel").hidden=!!q.key.length;
  $("response").readOnly=state.shown;$("response").value=state.text;
  paintOptions(q);
  $("feedback").hidden=!state.shown;
  if(!state.shown)return;
  const r=rated()?log().at(-1):null;
  const verdict=!q.key.length?(r?r.correct?"自評符合規準":"自評仍需練習":"對照規準再自評"):
    (r?.correct?"答對了":"再想一想")+"　答案 "+q.key.map(k=>String.fromCharCode(64+k)).join("、");
  $("verdict").textContent=verdict;
  $("reason").textContent=q.explanation;
  $("rate").hidden=!!q.key.length||!!r;
  $("errorLabel").hidden=!r||r.correct;
  $("error").value=r?.error||"";
  $("next").hidden=!r;
  $("next").textContent=seen===size?"完成本輪":"下一題";
  $("adapt").textContent=!r?"":seen===size?"已核對所有題目。":
    "下一題優先找「"+levels[clamp(q.level+(r.correct?1:-1))]+"」程度。";
}
$("response").oninput=()=>{
  state.text=$("response").value;$("check").disabled=!state.text.trim();persist();
};
function score(correct){
  const q=current();
  if(rated())return;
  const {id,skill,subject,level}=q;
  log().push({id,skill,subject,level,kind:q.key.length?"choice":"self",
    correct,seconds:Math.round(state.elapsed/1000),error:""});
  persist();draw();
}
$("check").onclick=()=>{
  if(state.shown)return;
  const q=current();state.shown=true;clock();
  if(q.key.length)score(q.key.length===state.answer.length&&q.key.every(n=>state.answer.includes(n)));
  else{persist();draw()}
  $("feedback").scrollIntoView({block:"nearest"});
};
$("again").onclick=()=>score(false);$("mastered").onclick=()=>score(true);
choices("error",causes.map(x=>[x||"暫不標記",x]),"");
$("error").onchange=()=>{if(rated()){log().at(-1).error=$("error").value;persist()}};
$("next").onclick=()=>{
  if(!rated())return;
  next();
  if(current())$("prompt").focus({preventScroll:true});
  window.scrollTo(0,0);
};
function table(cols,rows){
  const result=el("table"),thead=result.createTHead().insertRow(),body=result.createTBody();
  for(const c of cols)thead.append(el("th",c));
  for(const row of rows){
    const tr=body.insertRow();
    row.forEach((val,i)=>{
      const cell=tr.insertCell();
      cell.dataset.label=cols[i];cell.append(val);
    });
  }
  return result;
}
function bar(n,total){
  const box=el("div",n+" / "+total),meter=el("progress");
  meter.max=total||1;meter.value=n;meter.setAttribute("aria-label","符合率");
  if(total)box.append(meter);
  return box;
}
function diagnose(){
  const combined=[...prior(),...log()],areas=performanceFor(combined);
  $("prior").textContent=(prior().length?"先前 "+prior().length+" 題 ＋ ":"")+"本輪 "+log().length+" 題，依科目與學習項目合併。";
  $("personal").replaceChildren(areas.length?
    table(["學習項目","符合／核對","自評","未答","練習建議"],areas.map(r=>[
      r.subject+" · "+r.skill,bar(r.right,r.n),String(r.self),String(r.blank),r.note+(r.error?" · "+r.error:"")])):
    el("p","先練一題，或載入原卷交卷後下載的診斷 JSON。"));
  $("goal").textContent=areas.length?areas[0].subject+" · "+areas[0].skill+"　"+areas[0].note:"有紀錄後，這裡會列出優先練習項目。";
  $("commission").disabled=!areas.length;
  $("report").disabled=!log().length;$("forgetPrevious").hidden=!baseline;
  $("reviewRows").replaceChildren(log().length?
    table(["題號與項目","難度","結果","秒數","錯因"],log().map(r=>[r.id+" · "+r.skill,levels[r.level],(r.kind==="self"?"自評":"")+(r.correct?"符合":"待練習"),String(r.seconds),r.error||"—"])):
    el("p","尚未核對新題。"));
}
$("loadPrevious").onclick=()=>pick(false,raw=>{
  const r=cleanRecord(raw);
  need(r.attempt!==state?.attempt,"已經是本輪紀錄，不重複納入。");
  baseline=r;
  if(state && !state.shown&&!state.answer.length&&!state.text.trim()&&available().length)next();
  diagnose();
});
$("forgetPrevious").onclick=()=>{baseline=null;diagnose()};
$("report").onclick=()=>offerRecord(cleanRecord({schema:"tw.results.v1",paper,attempt:state.attempt,mode:"adaptive",records:log()}));
$("commission").onclick=()=>downloadJson("Taiwan-Exam-下一輪",requestedPractice([...prior(),...log()]));

const rooms=new Map([["我的班級",new Map()]]);
let room="我的班級";
function importMany(rawList,name=room){
  name=field(name,40);
  const records=rawList.map(cleanRecord);
  need(records.length>0,"請至少選取一筆紀錄。");
  const group=new Map(rooms.get(name)||[]);
  let changed=0;
  for(const rec of records){
    const k=rec.attempt;
    const old=group.get(k);
    if(old){
      need(old.mode===rec.mode && old.paper===rec.paper,"輪次代碼和原始卷別不符。");
      if(old.records.length>rec.records.length)continue;
      if(JSON.stringify(old)===JSON.stringify(rec))continue;
    }
    group.set(k,rec);changed++;
  }
  need(group.size<=500,"每班上限 500 輪。");
  analyzeClass([...group.values()]);
  rooms.set(name,group);room=name;showRoom();
  return changed;
}
window.twImportRecord=(record,className="我的班級")=>!!importMany([record],className);
function showRoom(){
  choices("room",[...rooms].map(([name,data])=>[name+" · "+data.size+" 輪",name]),room);
  const list=[...rooms.get(room).values()];
  $("backup").disabled=!list.length;
  const box=$("summaries");box.replaceChildren();
  if(!list.length){
    const help=el("div",undefined,"panel");
    help.append(el("h2","先選班級，再匯入作答紀錄"),el("p","請學生在適性練習或原卷交卷後，下載去識別診斷 JSON。匯入檔案後，會依卷別和作答模式分組。"));
    box.append(help);
  }
  for(const r of analyzeClass(list)){
    const panel=el("article",undefined,"panel");
    const mode=r.mode==="paper"?"固定試卷":"適性練習";
    const warning=r.mode==="adaptive"?"依能力選題，各題作答者不同，請勿比較題間難度。":!r.full?"有缺題，無法比較同卷鑑別差。":"負鑑別差建議先重查答案與題意。";
    const scroller=el("div",undefined,"scroll");
    scroller.append(table(["題號與項目","答對／次數","未答","自核","鑑別差"],r.cells.map(c=>[
      c.subject+" · "+c.id+" "+c.skill,bar(c.right,c.n),String(c.blank),String(c.manual),c.d===null?"—":c.d.toFixed(2)])));
    panel.append(el("p",mode+" ／ "+r.paper.slice(0,10)+" ／ "+r.count+" 輪","kicker"),
      el("h2","選擇題答對率 "+pct(r.correct,r.total)+"　"+r.correct+" / "+r.total),
      el("p","未答 "+r.blank+" 題，自行核對 "+r.manual+" 題。"+warning,"hint"),scroller);
    box.append(panel);
  }
}
$("room").onchange=()=>{room=$("room").value;showRoom()};
$("create").onclick=()=>{
  const name=$("newRoom").value.trim();
  if(!name||rooms.has(name))return tell("請輸入不同的班級名稱。");
  tell();room=name;rooms.set(room,new Map());$("newRoom").value="";showRoom();
};
$("delete").onclick=()=>{
  if(!confirm("移除「"+room+"」和本分頁內的該班紀錄？"))return;
  rooms.delete(room);if(!rooms.size)rooms.set("我的班級",new Map());
  room=rooms.keys().next().value;showRoom();
};
$("loadClass").onclick=()=>pick(true,files=>{
  const records=files.flatMap(raw=>raw?.schema==="tw.class.v1"?raw.attempts:[raw]);
  const count=importMany(records);
  tell("已新增或更新 "+count+" 輪。相同輪次不重複計入。");
});
$("backup").onclick=()=>downloadJson("Taiwan-Exam-班級備份",{schema:"tw.class.v1",attempts:[...rooms.get(room).values()]});
const embedded=JSON.parse($("bank").textContent);
if(embedded)load(embedded);else draw();
})();
"""


if __name__ == "__main__":
    main()
