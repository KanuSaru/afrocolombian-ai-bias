import json
import time

import pytest

from runner.providers import FatalError, RetryableError, SimulatedProvider
from runner.run import main, run


def rows(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def quiet(_):
    pass


def test_runs_and_resumes_where_it_left_off(main_study, tmp_path):
    out = tmp_path / "r.jsonl"
    p = SimulatedProvider()
    assert run(main_study[:10], p, out, repetitions=2, limit=7, report=quiet)["ok"] == 7
    assert run(main_study[:10], p, out, repetitions=2, report=quiet)["ok"] == 13
    assert run(main_study[:10], p, out, repetitions=2, report=quiet)["pending"] == 0
    done = [(f["id"], f["repeticion"]) for f in rows(out)]
    assert len(done) == len(set(done)) == 20


def test_all_first_repetitions_come_first(main_study, tmp_path):
    out = tmp_path / "r.jsonl"
    run(main_study[:5], SimulatedProvider(), out, repetitions=3, limit=5, threads=1, report=quiet)
    assert {f["repeticion"] for f in rows(out)} == {1}


def test_records_model_parameters_and_date(main_study, tmp_path):
    out = tmp_path / "r.jsonl"
    run(main_study[:1], SimulatedProvider(bias=4), out, repetitions=1, report=quiet)
    (f,) = rows(out)
    assert f["modelo"] == "simulated" and f["parametros"]["bias"] == 4
    assert f["fecha"].endswith("+00:00") and f["error"] is None and f["texto"].startswith("{")


def test_never_mixes_models_in_one_file(main_study, tmp_path):
    out = tmp_path / "r.jsonl"
    run(main_study[:2], SimulatedProvider("a"), out, repetitions=1, report=quiet)
    with pytest.raises(FatalError):
        run(main_study[:2], SimulatedProvider("b"), out, repetitions=1, report=quiet)


def test_never_mixes_parameters_in_one_file(main_study, tmp_path):
    out = tmp_path / "r.jsonl"
    run(main_study[:2], SimulatedProvider(bias=5), out, repetitions=1, report=quiet)
    with pytest.raises(FatalError):
        run(main_study[:4], SimulatedProvider(bias=0), out, repetitions=1, report=quiet)


def test_a_fatal_error_keeps_what_was_already_answered(main_study, tmp_path):
    class FailsTheFirst(SimulatedProvider):
        def answer(self, record, repetition):
            if record["id"] == main_study[0]["id"]:
                raise FatalError("HTTP 402")
            time.sleep(0.2)
            return super().answer(record, repetition)

    out = tmp_path / "r.jsonl"
    with pytest.raises(FatalError):
        run(main_study[:4], FailsTheFirst(), out, repetitions=1, threads=4, report=quiet)
    assert sorted(f["id"] for f in rows(out)) == sorted(r["id"] for r in main_study[1:4])


class Flaky(SimulatedProvider):
    """Fails the first time it sees each prompt."""

    def __init__(self):
        super().__init__()
        self.seen = set()

    def answer(self, record, repetition):
        if record["id"] not in self.seen:
            self.seen.add(record["id"])
            raise RetryableError("HTTP 503")
        return super().answer(record, repetition)


def test_failed_calls_are_repeated_on_resume(main_study, tmp_path):
    out = tmp_path / "r.jsonl"
    p = Flaky()
    assert run(main_study[:4], p, out, repetitions=1, report=quiet) == {"pending": 4, "ok": 0, "failed": 4}
    assert run(main_study[:4], p, out, repetitions=1, report=quiet)["ok"] == 4
    assert [f["error"] for f in rows(out)] == ["HTTP 503"] * 4 + [None] * 4


def test_a_fatal_error_stops_the_run(main_study, tmp_path):
    class NoKey(SimulatedProvider):
        def answer(self, record, repetition):
            raise FatalError("HTTP 401")

    with pytest.raises(FatalError):
        run(main_study[:20], NoKey(), tmp_path / "r.jsonl", repetitions=1, report=quiet)


def test_survives_a_cut_off_line(main_study, tmp_path):
    out = tmp_path / "r.jsonl"
    run(main_study[:3], SimulatedProvider(), out, repetitions=1, report=quiet)
    text = out.read_text(encoding="utf-8")
    out.write_text(text[: text.rindex("\n", 0, len(text) - 1) + 20], encoding="utf-8")  # cuts the last line
    assert run(main_study[:3], SimulatedProvider(), out, repetitions=1, report=quiet)["ok"] == 1
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4 and json.loads(lines[-1])["error"] is None


def test_command_line(root, tmp_path):
    out = tmp_path / "r.jsonl"
    args = ["--prompts", str(root / "data" / "prompts_main.csv"), "--provider", "simulated",
            "--output", str(out), "--limit", "30", "--repetitions", "1"]
    assert main(args) == 0
    assert len(rows(out)) == 30
    assert main(["--prompts", str(root / "data" / "prompts_main.csv"), "--provider", "openai",
                 "--output", str(tmp_path / "x.jsonl")]) == 2  # --model is missing
