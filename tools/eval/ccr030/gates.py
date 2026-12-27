"""B3-05/06. Reconcile four synthetic tracks; this tool has no release state."""
from score import BLOCKS, THRESHOLDS, score
from split import check, fields, run_cli, sealed, verify_seal, REAL_MINIMUM
from timing import ratio_ci, timing

TRACKS = ("synthetic", "regression", "cross_meeting", "security")


def assess(manifest, gold, outputs, observations, tracks):
    """Recompute both reports from the original ledgers. Never accept precomputed summaries."""
    scores = score(gold, outputs)
    times = timing(manifest, observations)
    for report in (manifest, scores, times, tracks):
        verify_seal(report)
        check(report["schema"] == "ccr030/1" and report["mode"] == "synthetic")
        check(report["run_id"] == manifest["run_id"])
        if report is not manifest:
            check(report["manifest_seal"] == manifest["seal"])
    check(not manifest["summary"]["revoked_groups"], "revoked")
    check(scores["task_count"] == manifest["task_count"] == len(manifest["tasks"]))
    expected = [t for t in manifest["tasks"] if t["partition"] == "holdout"]
    check(times["task_count"] == scores["execution"]["expected"] == len(expected))
    check(set(scores["groups"]) == {t["group"] for t in expected})
    fields(tracks, ("seal", "schema", "mode", "run_id", "manifest_seal", "score_seal", "time_seal",
                    "freeze", "tracks", "exposed"))
    check(tracks["score_seal"] == scores["seal"] and tracks["time_seal"] == times["seal"])
    freeze = tracks["freeze"]
    check(freeze == manifest["freeze"], "candidate_drift")
    check([(r["id"], r["group"]) for r in scores["tasks"]] ==
          [(t["id"], t["group"]) for t in expected])
    fields(tracks["tracks"], TRACKS)
    check(set(scores["hard_blocks"]) == set(BLOCKS))
    failures = set(scores["failures"])
    missing = set(scores["missing"] + times["missing"])
    if times["met"] is False:
        failures.add("time_gain")
    if times["support_gap"]:
        missing.add("timing_support")
    check(type(tracks["exposed"]) is bool)
    if tracks["exposed"]:
        failures.add("replace_exposed_groups")
    for name, track in tracks["tracks"].items():
        fields(track, ("candidate", "status", "blocks", "tasks", "triggers"))
        check(track["candidate"] == freeze["candidate"], "candidate_drift")
        status = track["status"]
        check(status in ("PASS", "FAIL", "NOT_EXECUTED"))
        fields(track["blocks"], BLOCKS)
        check(type(track["tasks"]) is int and track["tasks"] >= 0)
        if status == "FAIL":
            failures.add(name)
        if not track["tasks"] or status == "NOT_EXECUTED":
            missing.add(name)
        fields(track["triggers"], BLOCKS)
        for kind in BLOCKS:
            n, errors = track["triggers"][kind], track["blocks"][kind]
            check(type(n) is int and type(errors) is int and 0 <= errors <= n)
            if errors:
                failures.add(name + "/" + kind)
    for key in BLOCKS:
        if not any(t["triggers"][key] for t in tracks["tracks"].values()):
            missing.add("no_exercise_" + key)
        if scores["hard_blocks"][key]:
            failures.add("score/" + key)
    intervals = {}
    for metric, minimum in THRESHOLDS.items():
        n, d = map(sum, zip(*(group[metric] for group in scores["groups"].values())))
        point = scores["ratios"][metric]
        check((n, d) == (point["numerator"], point["denominator"]))
        if minimum is not None:
            if d == 0:
                missing.add(metric)
            elif n * 100 < d * minimum:
                failures.add(metric)
        intervals[metric] = ratio_ci(scores["groups"], metric)
    for name, support in scores["support"].items():
        if support["gap"]:
            missing.add("support_" + name)
    # No real material is admissible to this executable, even with perfect synthetic scores.
    missing.update(("real_authorization", "real_holdout", "independent_adjudication", "real_timing"))
    return sealed(dict(schema="ccr030/1", mode="synthetic", run_id=manifest["run_id"],
                       pilot_eligible=False, release=False, resume_writes=False,
                       status="FAIL" if failures else "NOT_EXECUTED", failures=sorted(failures),
                       missing=sorted(missing), real_gaps=REAL_MINIMUM, intervals=intervals,
                       time_interval=times["interval"], tracks=tracks["tracks"], freeze=freeze))


if __name__ == "__main__":
    run_cli(assess, "manifest", "gold", "outputs", "observations", "tracks")
