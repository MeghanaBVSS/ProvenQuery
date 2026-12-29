"""Live race: both queries run lap after lap on their own sandbox, at the same time.

A lap is one real execution, so progress is real as well. The contestants share the CPU, which makes this a
demonstration. The verified numbers are the ones from the isolated, interleaved experiment.
"""

import threading
import time
from typing import Any

from provenquery import events, services
from provenquery.db.models import Race
from provenquery.db.session import session
from provenquery.errors import Cancelled, ProvenQueryError
from provenquery.experiments import measure, sandbox

TARGET_SECONDS = 9.0
MAX_LAPS, MIN_LAPS = 60, 5


def run(race_id: str) -> None:
    with session() as s:
        race = s.get_one(Race, race_id)
        race.status = "running"
        iid = race.investigation_id
    inv, cand = services.winner_of(iid)
    with session() as s:
        from provenquery.db.models import Candidate

        cand = s.get_one(Candidate, race.candidate_id)
    template = sandbox.template_name(inv.connection_id)
    names = {"original": f"{sandbox.PREFIX}{race_id}_a", "optimized": f"{sandbox.PREFIX}{race_id}_b"}
    queries = {"original": inv.sql, "optimized": cand.sql}
    laps = max(MIN_LAPS, min(MAX_LAPS, int(TARGET_SECONDS * 1000 / max((inv.baseline or {}).get("median_ms", 1), 0.1))))
    out: dict[str, list[dict[str, Any]]] = {"original": [], "optimized": []}
    errors: list[Exception] = []
    with session() as s:  # known up front, so a live viewer can draw the whole track
        s.get_one(Race, race_id).laps = laps
    try:
        with sandbox.measuring():
            for n in names.values():
                sandbox.clone(template, n)
            if cand.ddl:
                with sandbox.connect(names["optimized"], race_id, 300, read_only=False) as c:
                    for d in cand.ddl:
                        c.execute(d)
            conns = {k: sandbox.connect(n, race_id, 60) for k, n in names.items()}
            for k, c in conns.items():  # warm up, so that both start from a hot cache
                measure.run_once(c, queries[k])
                measure.run_once(c, queries[k])
            events.emit(race_id, "race", "start", f"{laps} laps each", laps=laps)
            gate = threading.Barrier(2)
            zero = [0.0]

            def drive(side: str) -> None:
                try:
                    gate.wait(10)
                    zero[0] = zero[0] or time.perf_counter()
                    for i in range(laps):
                        if events.cancel_requested(race_id):
                            raise Cancelled("Cancelled by the user")
                        r = measure.run_once(conns[side], queries[side])
                        at = (time.perf_counter() - zero[0]) * 1000
                        lap = {"lap": i + 1, "ms": round(r.ms, 3), "at": round(at, 2), "rows": r.rows, "buffers": r.hit + r.read}
                        out[side].append(lap)
                        events.tick(race_id, side=side, **lap)
                    # Ticks are not stored, so this lets someone who opens the page late see a side that already finished.
                    events.emit(race_id, "race", "lane", f"{side.capitalize()} finished", side=side, laps=out[side])
                except Exception as e:
                    errors.append(e)

            threads = [threading.Thread(target=drive, args=(k,), daemon=True) for k in names]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            for c in conns.values():
                c.close()
        if errors:
            raise errors[0]
        total = {k: v[-1]["at"] for k, v in out.items()}
        result = {
            "laps": out, "total_ms": total, "winner": min(total, key=lambda k: total[k]), "speedup": round(total["original"] / max(total["optimized"], 0.001), 2),
            "sql": queries, "verified": {"speedup": cand.speedup, "baseline_ms": (cand.measurement or {})["baseline"]["median_ms"], "candidate_ms": (cand.measurement or {})["candidate"]["median_ms"]},
        }  # fmt: skip
        with session() as s:
            row = s.get_one(Race, race_id)
            row.status, row.result, row.laps = "completed", result, laps
        events.emit(race_id, "race", "finish", f"{result['winner'].capitalize()} wins", f"{result['speedup']}x over {laps} laps", speedup=result["speedup"])
    except Exception as e:
        msg = e.message if isinstance(e, ProvenQueryError) else str(e).splitlines()[0]
        with session() as s:
            row = s.get_one(Race, race_id)
            row.status, row.error = "cancelled" if isinstance(e, Cancelled) else "failed", msg
        events.emit(race_id, "race", "error", "Race stopped", msg)
    finally:
        sandbox.cleanup(race_id)
