"""Field mismatches found on real seven-subject authoring runs."""
import sys
from pathlib import Path

import pytest
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import check_paper_plan as plan
import emit_item_skeleton as draft
import run_hosted_workflow as flow
from hosted_subject_gates import answer_explanation_errors


@pytest.mark.parametrize('subject,n,labels', [
    ('數學A',1,'12345'),('數學B',8,'12345'),('自然',1,'ABCDE'),('社會',1,'ABCD'),
    ('國綜',1,'ABCD'),('英文',11,'ABCD'),('英文',21,'ABCDEFGHIJ'),('英文',31,'ABCDE'),('英文',49,'ABCDEF')])
def test_draft_choice_labels_match_the_booklet(subject,n,labels):
    item = draft.skeleton(subject,n)['question']
    form = plan.skeleton(subject,'NX',116)
    slot = next(s for s in form['items'] if s['id']==item['id'])
    assert slot['option_labels']==[o['label'] for o in item['options']]==list(labels)
    assert slot['planned_correct_labels']==[]


@pytest.mark.parametrize('subject', draft.SUBJECTS)
def test_printable_headings_without_losing_slot_links(subject):
    form = plan.skeleton(subject,'NX',116)
    titles = [s['title'] for s in form['sections']]
    assert all('占' in t and '分' in t for t in titles)
    assert {i['section_id'] for i in form['items']} <= {s['id'] for s in form['sections']}
    if subject == '英文':
        assert len(titles)==10
        assert form['metadata']['section_header_previews']['2']==form['sections'][2]['id']
        assert draft.skeleton(subject,slot_id='translation-1')['question']['number_display']=='1.'
        assert draft.skeleton(subject,slot_id='translation-2')['question']['number_display']=='2.'
    if subject=='社會':
        assert titles==['第壹部分、選擇題（占76分）','第貳部分、混合題或非選擇題（占68分）']
    if subject=='國寫':
        assert titles==['非選擇題（共二大題，占50分）']


def test_social_named_subpart_roundtrip():
    form=plan.skeleton('社會','NX',116)
    for slot in (x for x in form['items'] if x.get('subpart_id')):
        q=draft.skeleton('社會',slot['number'],slot['subpart_id'])['question']
        assert q['id']==slot['id'] and q['subpart_id']==slot['subpart_id']
    assert draft.skeleton('社會',44,'1')['question']==draft.skeleton('社會',44,'check')['question']


@pytest.mark.parametrize('dpi',[72,300,2400])
@pytest.mark.parametrize('pixels,acceptable',[(450,True),(140,False)])
def test_raster_sampling_independent_of_dpi(tmp_path,dpi,pixels,acceptable):
    path=tmp_path/'photo.png'
    bitmap=pymupdf.Pixmap(pymupdf.csRGB, (0,0,pixels,80),False)
    bitmap.clear_with(250)
    bitmap.set_dpi(dpi,dpi)
    bitmap.save(path)
    found=flow.asset_issues(path,{'width_percent':32},inline=False)
    assert (not found)==acceptable
    if not acceptable:
        assert f'{pixels} px' in found[0]


def test_selection_with_paraphrase_checks_the_actual_key():
    item={'number':1,'type':'single_choice','id':'q1',
          'options':[{'label':'A','text':'擴大電廠發電量'},{'label':'B','text':'同時間用電低於預期'}]}
    ans={'question_id':'q1','final_answer':'B','reasoning':['曲線低於原本的虛線，故選（B）。']}
    exam={'questions':[item],'answers':[ans],'metadata':{'subject':'社會'}}
    assert not answer_explanation_errors(exam)
    for text in ['故選（A）。','選（C）。','沒有任何原因。','若選(B)會誤判。','不可選（B）。','不應選（B）。']:
        ans['reasoning']=[text]
        assert answer_explanation_errors(exam)
    ans['reasoning']=['故選(B)，不能選(A)。']
    assert not answer_explanation_errors(exam)


def test_cloze_implicit_option_rows_match_saved_explicit_rows():
    members = [dict(id=f'q{n}',number=n,suppress_question_display=True,option_layout='row-4',
                    options=[{'label':letter, 'text':letter+'word'} for letter in 'ABCD']) for n in (11,12)]
    passage = 'A [[11]] and a [[12]].'
    legacy = passage + '\n\n11. (A) Aword (B) Bword (C) Cword (D) Dword\n\n12. (A) Aword (B) Bword (C) Cword (D) Dword'
    blocks, ids = flow.english_segment('q11', passage, members, 'test', 'prose')
    assert ids=={'q11','q12'}
    assert [b['number'] for b in blocks if b.get('option_row')]==[11,12]
    for text in (legacy, legacy.replace('\n\n','\n'), legacy.split('\n\n12.')[0]):
        assert flow.english_segment('q11', text, members, 'test', 'prose')==(blocks, ids)
    with pytest.raises(ValueError, match='cloze 11'):
        flow.english_segment('q11', legacy.replace('Aword','stale',1), members, 'test','prose')
def test_printed_chinese_subpart_unites_two_rubric_components():
    from check_paper_plan import authoring_slots, profile, skeleton
    from emit_item_skeleton import skeleton as item
    form,_=profile('國綜')
    slots=form['evidence']['structure_review']['slots']
    projected=authoring_slots('國綜',form)
    assert len(slots)==40 and len(projected)==39
    assert sum(x['score'] for x in projected)==sum(x['score'] for x in slots)==100
    rows=[s for s in skeleton('國綜','demo',116)['items'] if s['number']==32]
    assert [(s['id'],s['score']) for s in rows]==[('q32-1',2),('q32-2',4)]
    assert next(s for s in projected if s['id']=='q32-2')['maximum_characters']==30
    assert item('國綜',32,'2')['question']['score']==4
    parts=[item('國綜',n,str(p))['question'] for n in (32,33,34) for p in (1,2)]
    assert len({q['answer_label'] for q in parts})==6
    assert parts[1]['answer_label']=='32（2）' and parts[1]['subpart_label']=='（2）'
    assert item('國綜',slot_id='q32-2-1')['question']['score']==2
    assert authoring_slots('國綜',{'evidence':{'structure_review':{'slots':slots[:33]}}})==slots[:33]


def test_math_b_skeleton_starts_with_feedback_floor():
    from emit_item_skeleton import skeleton
    for n in (1,2,8,13,18):
        assert skeleton('數學B',n)['question']['item_spec']['difficulty_design']['minimum_linked_decisions']>=3


def test_mixed_math_prose_options_never_run_into_the_next_column(tmp_path):
    import hosted_body_templates as hb
    body=tmp_path/'body.ttf'
    body.write_bytes(pymupdf.Font('cjk').buffer)
    options=['當 x＜−1 時，f(x) 有意義','f(2)=0','對定義域內所有的 x，f(x)＜log 2',
             '方程式 f(x)=log(x/2) 恰有一個實根','若 f(x)＞log(3/2)，則 x＞5']
    spec={'subject':'數學A','booklet_role':'questions','blocks':[
        {'kind':'multiple','id':'q8','number':8,'text':'試選出正確的選項。','columns':2,
         'options':[{'label':f'({i})','text':s} for i,s in enumerate(options,1)]}]}
    hb.render(spec,tmp_path/'o.pdf',tmp_path/'o.json',body,asset_root=tmp_path)
    with pymupdf.open(tmp_path/'o.pdf') as pdf:
        page=pdf[0]
        labels=[page.search_for(f'({i})')[0] for i in range(1,6)]
        assert all(rect.y0>prev.y0+8 for prev,rect in zip(labels,labels[1:])),labels


@pytest.mark.parametrize('kind',['vec','seg'])
def test_exponent_paints_with_its_base_even_near_margin(tmp_path,kind):
    import hosted_body_templates as hb
    body=tmp_path/'body.ttf'
    body.write_bytes(pymupdf.Font('cjk').buffer)
    spec={'subject':'數學B','booklet_role':'solutions','blocks':[
        dict(kind='solution',id='q1',number=1,text='解答',
             steps=[{'rich':'甲'*n+'{{'+kind+':HP}}<sup>2</sup>。'} for n in range(32,43)])]}
    hb.render(spec,tmp_path/'powers.pdf',tmp_path/'report.json',body,asset_root=tmp_path)
    with pymupdf.open(tmp_path/'powers.pdf') as doc:
        bases=0
        for page in doc:
            chars=[c for block in page.get_text('rawdict')['blocks'] for line in block.get('lines',[])
                   for span in line['spans'] for c in span['chars']]
            for c in chars:
                if c['c']=='P':
                    bases+=1
                    assert any(d['c']=='2' and 0<d['origin'][0]-c['origin'][0]<12
                               and 1<c['origin'][1]-d['origin'][1]<10 for d in chars)
        assert bases==11


def test_fraction_answer_does_not_overlap_figure(tmp_path):
    import hashlib
    import hosted_body_templates as hb
    body=tmp_path/'body.ttf'
    body.write_bytes(pymupdf.Font('cjk').buffer)
    figure=tmp_path/'grid.png'
    bitmap=pymupdf.Pixmap(pymupdf.csRGB,(0,0,365,220),False)
    bitmap.clear_with(20)
    bitmap.save(figure)
    spec={'subject':'數學B','booklet_role':'questions','blocks':[
        dict(kind='fill',id='q14',number=14,text='如圖，所求兩向量的內積為 {{answer}}。（化為最簡分數）',
             rows=[3,1],figure='figure',assets={'figure':dict(path=figure.name,
             sha256=hashlib.sha256(figure.read_bytes()).hexdigest(),width_pt=146)})]}
    hb.render(spec,tmp_path/'fraction.pdf',tmp_path/'report.json',body,asset_root=tmp_path)
    with pymupdf.open(tmp_path/'fraction.pdf') as pdf:
        grid,photo=sorted([pymupdf.Rect(i['bbox']) for i in pdf[0].get_image_info()],key=lambda box:box.y0)
        assert photo.y0>grid.y1+2


def test_second_row_gets_the_same_tab_with_longer_left_option(tmp_path):
    import hosted_body_templates as hb
    body=tmp_path/'body.ttf'
    body.write_bytes(pymupdf.Font('cjk').buffer)
    spec={'subject':'自然','booklet_role':'questions','blocks':[
        dict(kind='choice',id='q1',number=1,text='請判讀。',columns=2,options=[
            {'label':f'({k})','text':v} for k,v in zip('ABCD',['小','一樣大','向東南移動二十公尺','向西'])])]}
    hb.render(spec,tmp_path/'pitch.pdf',tmp_path/'report.json',body,asset_root=tmp_path)
    with pymupdf.open(tmp_path/'pitch.pdf') as pdf:
        a,b,c,d=[pdf[0].search_for('('+label+')')[0] for label in 'ABCD']
        assert abs(a.y0-b.y0)<1 and abs(c.y0-d.y0)<1
        assert abs(b.x0-d.x0)<2 and d.x0-c.x0>160



def test_natural_plan_distinguishes_numbered_questions_from_scoring_units():
    metadata=plan.skeleton('自然','paper',116)['metadata']
    assert metadata['layout_contract_version']==5
    contract=metadata['natural_choice_form_contract']
    assert contract['profile_roc_year']==115
    assert contract['first_part_single_choice_count']==24
    assert contract['first_part_multiple_choice_count']==12
    assert contract['mixed_part_single_choice_count']==6
    assert contract['mixed_part_multiple_choice_count']==6
    assert contract['mixed_part_constructed_response_count']==8
    assert contract['multiple_selection_cue']=='（應選n項）'


def test_conditional_probability_not_miscounted_as_a_third_data_item():
    from validate_math_layout_contract import math_b_scope_errors
    codes=['D-11B-2','D-10-2','D-10-2','A-11B-1','G-11B-4','G-10-4','G-10-7',
           'F-11B-2','D-10-3','F-10-2','A-10-2','N-10-1','G-10-2','N-10-6','G-10-6',
           'G-11B-2','A-10-1','G-11B-3','G-11B-3','G-11B-3']
    items=[{'number':i,'prompt':'矩陣','item_spec':{'scope_codes':[code]}} for i,code in enumerate(codes,1)]
    issues=math_b_scope_errors(items,True)
    assert not issues,issues
    items[0]['item_spec']['scope_codes']=['D-10-2']
    issues=math_b_scope_errors(items,True)
    assert any('機率' in s for s in issues) and any('數據分析' in s for s in issues)


def test_natural_selection_count_and_score_never_break_inside_parentheses(tmp_path):
    import hosted_body_templates as hb
    body=tmp_path/'body.ttf'
    body.write_bytes(pymupdf.Font('cjk').buffer)
    blocks=[]
    for n in range(25,39):
        blocks.append(dict(kind='multiple',id=f'q{n}',number=n,text='甲'*n+'？（應選3項）',columns=2,
                           options=[{'label':f'({k})','text':'乙'} for k in 'ABCDE']))
        blocks.append(dict(kind='constructed',id=f'r{n}',number=n+20,text='甲'*n+'。',score=2))
    spec={'subject':'自然','booklet_role':'questions','blocks':blocks}
    hb.render(spec,tmp_path/'cue.pdf',tmp_path/'cue.json',body,asset_root=tmp_path)
    with pymupdf.open(tmp_path/'cue.pdf') as pdf:
        lines=[line.replace(' ','') for page in pdf for line in page.get_text().splitlines()]
        for cue in ['（應選3項）','（2分）']:
            assert sum(line.count(cue) for line in lines)==14,lines


def test_long_pairs_can_use_a_balanced_tab_and_the_odd_choice_gets_a_whole_row():
    from hosted_body_templates import _paired_pitch
    assert _paired_pitch([90,205,206,181,235],178,440)==220
    assert _paired_pitch([90,225,165,175,320],178,440)==178
    assert _paired_pitch([90,225,206,181,235],178,440) is None
    assert _paired_pitch([90,205,206,181,441],178,440) is None


def test_chinese_legacy_plan_allows_only_the_complete_source_ledger():
    from test_paper_plan import make_plan
    old=make_plan('國綜')
    assert not plan.validate(old)['errors']
    next(q for q in old['items'] if q['id']=='q32-2-1')['slot_id']='q32-2'
    assert any('scored slot' in error for error in plan.validate(old)['errors'])
