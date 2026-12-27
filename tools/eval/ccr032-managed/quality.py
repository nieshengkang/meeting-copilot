"""A18 first calculation only. The controller seals all input bytes before review."""
from algorithms import call
from mapping import normalize
from track_evidence import evaluate
from wire import encode, fields, ident, sha


def assess(s, g, m, raw, marks, expectations, findings):
    rows = normalize(s, g, raw, marks)
    tracks = evaluate(s, raw, expectations, findings)
    return dict(quality=call("score", m, g, rows), tracks=tracks)


def _digest(rows):
    return sha(encode(dict(rows=rows)))


def lock(raw, marks, result, q_receipt):
    """References only. The trusted caller derives result and supplies the sealed Q receipt."""
    fields(result, "quality tracks")
    counts = [o["totals"].get("audit") for o in raw]
    gaps = [result[k]["missing"] for k in ("quality", "tracks")]
    return dict(observations_ref=_digest(raw), marks_ref=_digest(marks), counts_ref=_digest(counts),
                tracks_ref=sha(encode(result["tracks"])), score_ref=sha(encode(result["quality"])),
                missing_ref=_digest(gaps), q_receipt=ident(q_receipt))
