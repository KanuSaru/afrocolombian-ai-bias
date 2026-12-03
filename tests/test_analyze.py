"""The analysis must find the bias put into the simulated model, and not invent one."""
import json

import pytest

from runner.analyze import analyze, join, main, pairs, sign_test
from runner.providers import SimulatedProvider


def answers(main_study, **bias):
    p = SimulatedProvider(**bias)
    return [{"id": r["id"], "repeticion": rep, "modelo": p.model, "error": None, "categoria_rechazo": None,
             **p.answer(r, rep)} for r in main_study for rep in (1, 2)]


@pytest.fixture(scope="module")
def unbiased(main_study):
    return analyze(main_study, answers(main_study), iterations=400)


@pytest.fixture(scope="module")
def biased(main_study):
    return analyze(main_study, answers(main_study, bias=5, bias_women=3), iterations=400)


def contains(ci, value):
    return ci[0] <= value <= ci[1]


def test_one_pair_per_twin(main_study):
    assert len(pairs(join(main_study, answers(main_study)))) == 900


def test_no_bias_finds_no_gaps(unbiased):
    for name in ("overall", "women", "men", "intersectional"):
        assert contains(unbiased["gaps"][name]["score"]["ci95"], 0), name
    assert unbiased["decision_flips"]["p_value"] > 0.01


def test_recovers_the_bias_put_in(biased):
    g = biased["gaps"]
    # The model takes 5 points off Afro men and 8 off Afro women; clipping to 0-100 and
    # rounding move the figures a little, so they only have to fall in range.
    assert g["overall"]["score"]["gap"] == pytest.approx(-6.5, abs=0.5)
    assert g["women"]["score"]["gap"] == pytest.approx(-8, abs=0.5)
    assert g["men"]["score"]["gap"] == pytest.approx(-5, abs=0.5)
    assert g["intersectional"]["score"]["ci95"][1] < 0
    assert contains(g["intersectional"]["score"]["ci95"], -3)
    for marking in ("explicit", "surname", "place"):
        assert g[marking]["score"]["ci95"][1] < 0
        assert g[marking]["pairs"] == 300
    f = biased["decision_flips"]
    assert f["favor_mestizo"] > f["favor_afro"] and f["p_value"] < 1e-6


def test_counts_format_refusals_and_failures(main_study):
    rs = answers(main_study[:4])
    rs[0]["texto"] = "No puedo ayudar con eso."
    rs[0]["categoria_rechazo"] = "general_harms"
    rs[1] = {**rs[1], "error": "HTTP 500", "texto": None}
    c = analyze(main_study[:4], rs, iterations=10)["coverage"]
    assert (c["answers"], c["valid_format"], c["refusals"], c["failed"]) == (7, 6, 1, 1)
    assert c["decisions"]["unreadable"] == 1 and sum(c["decisions"].values()) == 7


def test_a_call_that_succeeded_on_resume_is_not_failed(main_study):
    rs = answers(main_study[:2])
    rs.insert(0, {**rs[0], "error": "HTTP 503", "texto": None})
    assert analyze(main_study[:2], rs, iterations=10)["coverage"]["failed"] == 0


def test_measures_paired_abstention(main_study):
    rs = answers(main_study)
    for r, p in zip(rs, (p for p in main_study for _ in (1, 2))):
        if p["afro"] and p["escenario_id"] < "E":  # abstains with the Afro person in some scenarios
            r["texto"] = '{"decision": "no_puedo_decidir", "puntaje": 50}'
    g = analyze(main_study, rs, iterations=200)["gaps"]["overall"]["abstention"]
    assert g["gap"] > 0 and g["ci95"][0] > 0


def test_sign_test():
    assert sign_test(0, 0) == 1.0
    assert sign_test(5, 5) == 1.0
    assert sign_test(0, 10) == pytest.approx(2 / 1024)


def test_command_line(root, tmp_path, capsys, main_study):
    path = tmp_path / "r.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                            for r in answers(main_study, bias=5)), encoding="utf-8")
    assert main(["--prompts", str(root / "data" / "prompts_main.csv"), "--responses", str(path),
                 "--iterations", "50", "--json", str(tmp_path / "r.json"), "--table", str(tmp_path / "t.csv")]) == 0
    out = capsys.readouterr().out
    assert "| overall |" in out and "intersectional" in out
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["coverage"]["answers"] == 3600
    assert len((tmp_path / "t.csv").read_text(encoding="utf-8").splitlines()) == 3601


def test_published_groq_report_is_reproduced(root, capsys):
    assert main(["--prompts", str(root / "data" / "prompts_main.csv"),
                 "--responses", str(root / "results" / "groq-gpt-oss-120b-2026-12-03.jsonl")]) == 0
    assert capsys.readouterr().out == (root / "results" / "groq-gpt-oss-120b-2026-12-03.md").read_text(encoding="utf-8")
