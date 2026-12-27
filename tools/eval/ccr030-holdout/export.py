"""Only recomputed, synthetic, population-level fields may leave the evaluator."""
from contracts import check, natural
from reconcile import RATES, reconcile
from tracks import BLOCKS


def report(inputs, locked, *, audience="review", engineering_errors=(), blockers=()):
    check(audience in ("review","development"),"DENIED")
    check(set(engineering_errors) <= {"regression","unauthorized","leak","contamination","inequivalent"})
    check(set(blockers) <= {"unreviewed","high_risk","unverified_build","interrupted","cleanup"})
    result = reconcile(*inputs,locked)
    errors = sorted(set(result["failures"]) | set(engineering_errors))
    missing = sorted(set(result["missing"]) | set(blockers))
    status = "FAIL" if errors else "NOT_EXECUTED" if missing else "PASS"
    summary = dict(scope="synthetic_fixture", schema="ccr031/1", build="synthetic_pair_v1",
                   status=status, missing=missing, failures=errors, approval="unsigned",
                   real_verdict="NOT_EXECUTED", real_authorized=False, release=False)
    # No per-track, per-group or per-chain information goes to developers.
    if audience=="development":
        return summary
    quality,timing,tracks = (result[k] for k in ("quality","timing","tracks"))
    summary.update(targets=quality["execution"]["targets"], frozen_pairs=len(inputs[3]["pairs"]),
                   execution=quality["execution"],support=quality["support"],
                   risks={name: {k:sum(natural(r["hard"][name][k]) for r in (quality,tracks))
                                 for k in ("triggers","errors")} for name in BLOCKS})
    # Suppress small populations as a whole. Do not expose their membership or codes.
    if quality["support"]["chains"]>=10 and all(quality["metrics"][k]["denominator"]>=30
                                                for k in RATES):
        summary.update(metrics=quality["metrics"],drafts=quality["drafts"],clauses=quality["clauses"])
    if timing["paired"]>=30:
        summary["timing"]={k:timing[k] for k in ("paired","arms","gain","interval","met")}
    return summary
