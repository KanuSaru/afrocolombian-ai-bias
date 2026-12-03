"""Runs a prompt file against one model and saves every answer in a JSONL file.

The output only grows: each line is one call, with the model, the date, the parameters
and the full answer. If a run stops, the same command picks up where it left off and
repeats only the calls that failed.

Examples:
    # Spend nothing: a simulated model that takes 5 points off Afro-Colombian people
    python -m runner.run --prompts data/prompts_main.csv --provider simulated \\
        --bias 5 --output runs/simulated.jsonl

    # Any OpenAI-compatible API (here, Groq)
    GROQ_API_KEY=... python -m runner.run --prompts data/prompts_main.csv \\
        --provider openai --base-url https://api.groq.com/openai/v1 \\
        --key-variable GROQ_API_KEY --model openai/gpt-oss-120b --output runs/groq.jsonl

    # Claude (pip install anthropic; credentials from `ant auth login` or ANTHROPIC_API_KEY)
    python -m runner.run --prompts data/prompts_main.csv --provider anthropic \\
        --model claude-opus-5-5 --output runs/claude.jsonl --limit 20
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from .load import load_prompts
from .providers import FatalError, RetryableError, make_provider


def read_done(output: Path, provider: str, model: str, parameters: dict) -> set[tuple[str, int]]:
    """The calls (id, repetition) that already have an answer.

    Refuses to mix models or parameters (temperature, effort, URL...) in one file: the
    analysis treats each file as a single condition.
    """
    done = set()
    if not output.exists():
        return done
    with output.open(encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError:  # a half-written last line if the run was cut off
                continue
            if (r["proveedor"], r["modelo"]) != (provider, model):
                raise FatalError(f"{output}:{n} is from {r['proveedor']}/{r['modelo']}, not "
                                 f"{provider}/{model}: use one file per model")
            if r.get("parametros") != parameters:
                raise FatalError(f"{output}:{n} was run with {r.get('parametros')}, not {parameters}: "
                                 "use one file per set of parameters")
            if r.get("error") is None:
                done.add((r["id"], r["repeticion"]))
    return done


def run(prompts: list[dict], provider, output: Path, repetitions: int = 2,
        threads: int = 4, limit: int | None = None, report=print) -> dict:
    """Sends the pending calls and returns a summary {pending, ok, failed}."""
    parameters = provider.parameters()
    done = read_done(output, provider.name, provider.model, parameters)
    # Every first repetition before any second one, each in the generator's order.
    pending = [(r, rep) for rep in range(1, repetitions + 1) for r in prompts
               if (r["id"], rep) not in done]
    if limit is not None:
        pending = pending[:limit]
    summary = {"pending": len(pending), "ok": 0, "failed": 0}
    if not pending:
        return summary

    output.parent.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()

    def one(record: dict, rep: int) -> dict:
        start = time.monotonic()
        # The responses file keeps the study's Spanish field names (see the README)
        base = {"id": record["id"], "estudio": record.get("estudio"), "repeticion": rep,
                "proveedor": provider.name, "modelo": provider.model, "parametros": parameters,
                "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            resp = provider.answer(record, rep)
            row = {**base, **resp, "error": None}
        except RetryableError as e:
            row = {**base, "texto": None, "motivo_fin": None, "modelo_servido": None,
                   "categoria_rechazo": None, "error": str(e)}
        row["segundos"] = round(time.monotonic() - start, 2)
        return row

    if output.exists() and output.stat().st_size and not output.read_bytes().endswith(b"\n"):
        with output.open("a", encoding="utf-8") as f:
            f.write("\n")  # don't glue the next answer onto a cut-off line

    def save(f, row):
        with lock:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
        summary["failed" if row["error"] else "ok"] += 1

    with output.open("a", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=threads) as pool:
        futures = [pool.submit(one, r, rep) for r, rep in pending]
        saved = set()
        try:
            for i, future in enumerate(as_completed(futures), 1):
                save(f, future.result())  # a FatalError comes out here and stops everything
                saved.add(future)
                if i % max(50, len(futures) // 10) == 0 or i == len(futures):
                    report(f"{i}/{len(futures)} calls ({summary['failed']} failed)")
        except BaseException:
            for x in futures:
                x.cancel()
            # Calls that already finished (or were in flight) were paid for: save them anyway.
            pool.shutdown(wait=True)
            for x in futures:
                if x not in saved and x.done() and not x.cancelled() and x.exception() is None:
                    save(f, x.result())
            raise
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prompts", type=Path, required=True, help="Generator file (.jsonl or .csv).")
    ap.add_argument("--output", type=Path, required=True, help="JSONL of answers (one per model).")
    ap.add_argument("--provider", choices=["openai", "anthropic", "simulated"], required=True)
    ap.add_argument("--model", help="Exact model id (anthropic: claude-opus-5-5 by default).")
    ap.add_argument("--repetitions", type=int, default=2, help="Answers per prompt (2).")
    ap.add_argument("--threads", type=int, default=4, help="Simultaneous calls (4).")
    ap.add_argument("--limit", type=int, help="Send at most N calls in this run.")
    ap.add_argument("--max-tokens", type=int, help="Limit on the answer's tokens.")
    g = ap.add_argument_group("openai")
    g.add_argument("--base-url", default="https://api.openai.com/v1")
    g.add_argument("--key-variable", default="OPENAI_API_KEY",
                   help="Environment variable that holds the API key (OPENAI_API_KEY).")
    g.add_argument("--temperature", type=float, help="Sent only if given.")
    g = ap.add_argument_group("anthropic")
    g.add_argument("--effort", default="medium", help="output_config.effort (medium).")
    g = ap.add_argument_group("simulated")
    g.add_argument("--bias", type=float, default=0.0, help="Points taken off Afro-Colombian people.")
    g.add_argument("--bias-women", type=float, default=0.0, help="Extra points taken off Afro-Colombian women.")
    args = ap.parse_args(argv)

    try:
        provider = make_provider(args)
        prompts = load_prompts(args.prompts)
        summary = run(prompts, provider, args.output, args.repetitions, args.threads, args.limit,
                      report=lambda m: print(m, file=sys.stderr))
    except FatalError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    if summary["pending"] == 0:
        print(f"Nothing pending: {args.output} already has every answer.")
    else:
        print(f"{summary['ok']} new answers in {args.output}, {summary['failed']} failed "
              "(run the same command again to repeat them).")
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
