"""A printed correct option is not itself a distractor."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from validate_math_difficulty_design import validate_item


def outcomes(answer, claimed, rejected=()):
    paths = [{"id":str(i),"predicted_outcome":text,"error":f"mistake {i}",
              "decision":"reject_correct" if text in rejected else "accept_incorrect"}
             for i,text in enumerate(claimed)]
    item = {"id":"t","number":8,"score":5,"type":"multiple_choice",
            "options":[{"label":str(i),"text":text} for i,text in enumerate(["12","17","28","−4","5/2"],1)],
            "item_spec":{"difficulty_design":{"misconception_paths":paths}}}
    errors,_ = validate_item(item, {}, "數學A", final_answer=answer)
    return [msg for msg in errors if "misconception outcome" in msg]


def test_full_option_not_a_short_substring_and_no_credit_for_keys():
    assert outcomes("123",["12","17","28"])
    assert outcomes("123",["12","4","5/2"])
    assert not outcomes("123",["12","-4","５／２"])


def test_four_of_five_cannot_hide_missing_false_option():
    assert outcomes("1234",["12","17","28"],["12","17"])
    assert outcomes("1234",["12","17","5/2"])
    assert not outcomes(["1","2","3","4"],["12","17","5/2"],["17"])


def test_five_of_five_requires_two_different_rejection_paths():
    assert outcomes("12345",["12","12","28"],["12"])
    assert not outcomes("12345",["12","17","28"],["12","28"])
