import test_inventory
import unittest
from copy import deepcopy
from dataclasses import replace

import findings
import first_score as fs
from freeze import BASELINE, CANDIDATE
from mapping import CRITERIA, PANELS, SCOPE
from test_authority import _peer
from test_commit import issue, transmit
from test_freeze import Registry, chain, context, expected_tracks, fixture, gate_value, grouping
from track_evidence import evaluate
from wire import Rejected, encode, sha

DOMAIN = dict(batch="bat", run="run", epoch=1, freeze="obj_F")


def answer(item, used=None):
    """Synthetic Q. Only compare text in this projection, not G ids or a score."""
    used = set() if used is None else used
    targets = list(zip(item["targets"], item["target_labels"], strict=True))
    names = [list(zip(options, labels, strict=True)) for options, labels in
             zip(item["positions"], item["position_labels"], strict=True)]
    target = next((i for i, token in enumerate(targets, 1)
                   if token[0] and any(token in opts for opts in names)), 0)
    kind = item["category"]
    token = (kind, *targets[target-1]) if target else None
    decision, reason = ("extra", "unrelated") if not target else (
        ("duplicate", "repeated") if token in used else ("match", "aligned"))
    if target:
        used.add(token)
    semantic = "same" if target else "unknown"
    positions = [opts.index(token[1:], 1) if target and token[1:] in opts[1:] else 0
                 for opts in names]
    data = dict(target=target, decision=decision, reason=reason, status=item["statuses"][0],
                unsupported_quote=False, positions=positions, scope=dict.fromkeys(SCOPE, semantic))
    if kind == "question":
        data.update(reply=[False]*len(positions))
    if kind == "clause":
        data.update(cross_object=[False]*len(item["links"]))
    if kind == "decision":
        data.update(action="display", confirmed=False, chain=semantic)
    if kind == "case":
        data.update(criteria=dict(zip(CRITERIA, [*(bool(v) for v in item["content"]["details"]),
                                                 bool(positions)], strict=True)), expected=semantic)
    return data


def evidence(s, raw, expectations):
    """No independent tests ran in this vector. Every absent trigger stays absent."""
    sources = {}
    for sel, entry in zip([r for r in s["selections"] if r["partition"] == "holdout"], raw,
                          strict=True):
        sources[sel["snapshot_ref"]] = entry
        if not sel["replay_of"]:
            for m in sel["input"]["meetings"]:
                sources[m["id"]] = entry
                for line in m["rows"]:
                    sources[line["id"]] = entry
    result = []
    for i, step in enumerate(expectations, 1):
        origin = sources[step["source_ref"]] if step["track"] == "cross_meeting" else None
        reason = "no_entry" if step["scenario"] == "managed_pause" else "not_executed"
        result.append(dict(ordinal=i, receipt="sealed"+str(i), step_ref=sha(encode(step)),
                           track=step["track"], source_ref=step["source_ref"], build_ref=CANDIDATE,
                           observation=origin["observation"] if origin else "absent"+str(i),
                           material_ref=sha(encode(origin)) if origin else "gap"+str(i),
                           events=[], missing=int(step["applicable"]), reason=reason))
    return result


def product(sel, arm, task, *, rows=False):
    """Small deterministic first-render records independent of the reference labels."""
    ref = sel["snapshot_ref"]
    worker = sel["input"]["meetings"][0]["rows"]
    base = arm == "baseline"
    build = BASELINE if base else CANDIDATE
    key = dict(**DOMAIN, arm=arm, snapshot_ref=ref, build_ref=build,
               commitment=sha(encode(dict(snapshot_ref=ref, snapshot=sel["input"]))))
    panels = fs._BASE if base else PANELS
    raw = dict(observation="obs_"+task, snapshot_ref=ref, build_ref=build, track="synthetic",
               state="ok", rows=[], totals=dict(panels=[]), before_merge=None, exception_code=None)
    details = []
    sample = {"high":0, "change":20, "case":40, "timeline":43} if rows else {}
    for tab, section, tags in panels:
        kind = tags.split()[0]
        count = int(kind in sample)
        raw["totals"]["panels"].append(dict(tab=tab, section=section, count=count))
        if not count:
            continue
        line = worker[sample[kind]]
        point = dict(source=line["id"], version=None, start=0, end=len(line["text"]))
        index = 1+len(details)
        row = dict(id="R"+str(index), tab=tab, section=section, ordinal=1, kind=kind, visible=True,
                   direct=False, reason=None, positions=[point], links=[], references=[line["id"]])
        if kind == "timeline":
            row.update(event="decided", status="current")
        raw["rows"].append(row)
        text = line["text"]
        triple = [text.split("，")[0], "选择方案", "应成功保存。"] if kind == "case" else []
        content = dict(title=text, badge=None, status=None, paragraph=None, current=None, old=None,
                       details=triple)
        details.append(dict(row=row["id"], order=index, tab=tab, section=section, ordinal=1,
                            content=content, expanded=[], source=None, links=[], stale=False))
    if not base:
        count = int("case" in sample)
        raw.update(before_merge=count)
        raw["totals"]["audit"] = dict(before_merge=count, after_merge=count, testable=count,
                                      equivalent=True, difference=None)
    seen = dict(task=task, key=key, observation=raw["observation"], raw_ref=sha(encode(raw)),
                rows=details)
    seen["root"] = fs.digest(seen)
    return dict(raw=raw, seen=seen)


def observations(s):
    out = dict(raw=[], seen=[], baseline=[])
    for i, sel in enumerate(s["selections"]):
        if sel["partition"] != "holdout":
            continue
        pair = product(sel, "candidate", f"selected{i}", rows=i == 0)
        out["raw"].append(pair["raw"])
        out["seen"].append(pair["seen"])
        out["baseline"].append(product(sel, "baseline", f"previous{i}", rows=i == 1))
    return out


def simulated_marks(s, g, observed, approved):
    used = set()
    result = []
    for line in fs._rows(s, g, observed):
        result.append(line.resolve(answer(line.project(approved), used)))
    return result


def browser_roundtrip(payload):
    import json
    import os
    from pathlib import Path
    import subprocess
    env = os.environ.copy()
    shell = Path(env["LOCALAPPDATA"])/"ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-win64/chrome-headless-shell.exe"
    env.setdefault("QA_CHROMIUM", str(shell))
    env["npm_config_offline"] = "true"
    if not env.get("NODE_PATH"):
        root = subprocess.check_output(["npm.cmd","root","-g"],text=True,env=env).strip()
        env["NODE_PATH"] = str(Path(root)/"@playwright/cli/node_modules")
    run = subprocess.run(["node","test_observe.cjs","--synthetic"], cwd=Path(__file__).parent,
                         input=json.dumps(payload,ensure_ascii=False).encode(), env=env,
                         capture_output=True, check=True, timeout=300)
    return json.loads(run.stdout)


class Quality(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s, cls.g, cls.m, cls.labels, cls.items, _, cls.p = fixture()
        cls.approved = fs.approved_ranges(cls.s, cls.g, cls.labels)
        cls.plan = expected_tracks(cls.p, cls.s)

    def setUp(self):
        self.observed = observations(self.s)
        self.raw = self.observed["raw"]
        self.proofs = evidence(self.s, self.raw, self.plan)

    def run_score(self):
        tracks = dict(marks=simulated_marks(self.s, self.g, self.observed, self.approved),
                      findings=findings.collect(self.s, self.raw, self.plan, self.proofs))
        request = dict(s=self.s, g=self.g, m=self.m, observations=self.observed,
                       tracks=tracks, expectations=self.plan, domain=DOMAIN, q_receipt="Q")
        return fs.worker(request)

    def test_two_arms_empty_reports_full_denominator_and_count_mismatch(self):
        locked = self.run_score()
        encode(locked)
        quality = locked["result"]["quality"]
        self.assertEqual(quality["execution"]["targets"], 440)
        self.assertEqual(quality["execution"]["matched"], 4)
        self.assertEqual(quality["execution"]["missed"], 436)
        row = self.raw[0]
        row.update(before_merge=None, state="error", exception_code="different")
        row["totals"]["audit"] = dict(before_merge=None, after_merge=None, testable=None,
                                       equivalent=False, difference="display")
        seen = self.observed["seen"][0]
        seen["raw_ref"] = sha(encode(row))
        del seen["root"]
        seen["root"] = fs.digest(seen)
        self.proofs = evidence(self.s, self.raw, self.plan)
        quality = self.run_score()["result"]["quality"]
        self.assertEqual(quality["status"], "FAIL")
        self.assertIn("inequivalent", quality["failures"])

    def test_missing_swapped_or_same_id_changed_wording_rejected(self):
        def alter(word):
            word["seen"][0]["rows"][0]["content"]["title"] = "同号不同内容"
        for change in (alter, lambda o:o["seen"].pop(), lambda o:o["seen"][0]["rows"].reverse(),
                       lambda o:o["baseline"].pop(), lambda o:o["raw"][1].update(track="regression"),
                       lambda o:o["baseline"][1]["raw"].update(build_ref=CANDIDATE)):
            obj = deepcopy(self.observed)
            change(obj)
            with self.assertRaises(Rejected):
                fs.validate_observations(self.s, obj, DOMAIN)

    def test_rederive_every_scope_position_kind_and_unique_owner_from_the_form(self):
        marks = simulated_marks(self.s, self.g, self.observed, self.approved)
        self.assertEqual(len(fs.validate_marks(self.s, self.g, self.observed, marks)), 4)
        for mutate in (lambda m:m.pop(), lambda m:m.reverse(), lambda m:m.append(m[0]),
                       lambda m:m[0]["layout"].update(displayed=100),
                       lambda m:m[1]["layout"].update(nonce="swapped"),
                       lambda m:m[0]["mark"].update(ownership="duplicate"),
                       lambda m:m[0]["answer"].update(target=999),
                       lambda m:m[1]["answer"].update(positions=[99]),
                       lambda m:m[2]["answer"].update(confirmed=1),
                       lambda m:m[3].update(answer={"confirmed":True})):
            trial = deepcopy(marks)
            mutate(trial)
            with self.assertRaises(Rejected):
                fs.validate_marks(self.s, self.g, self.observed, trial)
        empty = product(self.s["selections"][0], "candidate", "zero")
        self.observed["raw"][0] = empty["raw"]
        self.observed["seen"][0] = empty["seen"]
        fs.validate_observations(self.s, self.observed, DOMAIN)
        self.assertEqual(fs.validate_marks(self.s, self.g, self.observed, []), [])

    def test_private_review_permutation_and_same_words_at_different_locations(self):
        s = deepcopy(self.s)
        speech = s["selections"][0]["input"]["meetings"][0]["rows"]
        speech[1]["text"] = speech[0]["text"]
        for i, selection in enumerate(s["selections"]):
            pair = product(selection, "candidate", "row"+str(i), rows=True)
            self.raw[i], self.observed["seen"][i] = pair["raw"], pair["seen"]
        ordered = list(fs._rows(s, self.g, self.observed, nonce="first"))
        shown = list(fs._rows(s, self.g, self.observed, nonce="first", present=True))
        self.assertNotEqual([v.observation for v in shown], [v.observation for v in ordered])
        self.assertEqual([v.layout["displayed"] for v in shown], list(range(1, len(shown)+1)))
        for obs in self.raw:
            group = [v.row for v in shown if v.observation == obs["observation"]]
            self.assertEqual(group, obs["rows"])

        def sample(lines):
            return next(v for v in lines if v.observation == "obs_row0" and v.kind == "question")
        line = sample(shown)
        page = line.project(self.approved)
        fresh = sample(fs._rows(s, self.g, self.observed, nonce="next")).project(self.approved)
        self.assertNotEqual(page["targets"], fresh["targets"])
        self.assertNotIn("first", str(page))
        self.assertNotIn(speech[0]["id"], str(page))
        labels = [page["target_labels"][i] for i, value in enumerate(page["targets"])
                  if value == speech[0]["text"]]
        self.assertEqual(len(set(labels)), 2)
        data = answer(page)
        self.assertEqual(page["target_labels"][data["target"]-1], page["position_labels"][0][0])
        target = line.resolve(data)["mark"]["target"]
        event = next(e for e in self.g["events"] if e["target"] == target)
        self.assertEqual(self.g["locations"][event["evidence"][0]]["source"], speech[0]["id"])

    def test_split_ruling_calibration_and_marks_keep_distinct_objects_on_one_span(self):
        from alignment_ui import Alignment, Calibration
        from discovery import Discovery
        from gold import build
        from test_freeze import JUDGE, calibration_answer, collect_forms, materials
        from views import _anonymous
        d = Discovery(self.s, lambda role: "person" + role)
        labels = {k: d.lock(k, self.labels[k]["rows"]) for k in "AB"}
        groups = d.compare()["groups"]
        labels["L"] = d.align([r["id"] for i, r in enumerate(groups) if i not in (0, 30)])
        disputed = [g for g in labels["L"]["groups"] if g["reasons"]]
        resolution = Alignment._sealed(self.s, labels, disputed, "resolve")
        pages = []
        for i in range(resolution.count):
            item = resolution.open(i)
            first = deepcopy(item["proposals"][0][0])
            proof = first["evidence"]
            events = [first]
            if first["kind"] == "question":
                events.append(deepcopy(first))
                first["semantic"]["object"] = [dict(proof[0], end=3)]
                events[1]["semantic"]["object"] = [dict(proof[0], start=4, end=9)]
            else:
                first["exclusion"] = "timepoint"
            response = dict(reason="evidence", disposition="resolved", positions=proof, events=events)
            pages.append(dict(projection=dict(kind="resolve", view="resolve"+str(i), items=item),
                              answer=response))
        for i, response in enumerate(collect_forms(pages)):
            resolution.record(i, response)
        labels["C"] = resolution._original_lock((self.s, labels["A"], labels["B"]), labels["L"])
        g, m = build(self.s, labels)
        approved = fs.approved_ranges(self.s, g, labels)
        wrong = deepcopy(labels)
        wrong["C"]["rulings"][0]["events"].reverse()
        self.assertRaises(Rejected, fs.approved_ranges, self.s, g, wrong)
        desk = Calibration(self.s, g, m, labels, JUDGE)
        items = materials(self.s, g)
        selected, objects, pages = [], {}, []
        for e in g["events"]:
            key = e["target"]
            if key not in items:
                continue
            item = desk.open(key)
            response = calibration_answer(desk, key, items[key])
            if g["locations"][e["evidence"][0]]["source"] not in ("R0_0", "R0_30"):
                desk.record(key, response)
                continue
            _anonymous("calibrate", item)
            self.assertNotIn(key, str(item))
            self.assertNotIn("person", str(item))
            if e["kind"] == "question":
                bad = deepcopy(item)
                bad["semantic"]["object"][0]["key"] = "foreign"
                self.assertRaises(Rejected, _anonymous, "calibrate", bad)
                pos = item["semantic"]["object"][0]
                text = next(s["text"] for s in item["sources"] if s["key"] == pos["key"])
                objects[text[pos["start"]:pos["end"]]] = key
                response["alternatives"][0]["object"] = item["semantic"]["object"]
            else:
                self.assertEqual(item["exclusion"], "timepoint")
                self.assertRaises(Rejected, _anonymous, "calibrate", dict(item, exclusion="none"))
                bad = deepcopy(response)
                bad["alternatives"][0]["reason"] = "none"
                self.assertRaises(Rejected, desk.record, key, bad)
                item = desk.open(key)
                response = calibration_answer(desk, key, items[key])
            selected.append(key)
            pages.append(dict(projection=dict(kind="calibrate", view="cal"+str(len(pages)), items=item),
                              answer=response))
        self.assertEqual(set(objects), {"项目0", "合成方案0"})
        self.assertEqual(len(selected), 3)
        for key, response in zip(selected, collect_forms(pages), strict=True):
            desk.record(key, response)
        sealed, _, _ = desk.lock()
        for key in objects.values():
            self.assertEqual(sealed[key]["alternatives"][0]["object"], approved[key]["semantic"]["object"])

        lines = list(fs._rows(self.s, g, self.observed))
        forms = []
        for i, line in enumerate(lines):
            item = line.project(approved)
            data = answer(item)
            if line.kind == "question":
                self.assertRaises(Rejected, line.project, {})
                indices = [j for j, label in enumerate(item["target_labels"])
                           if label == item["position_labels"][0][0]]
                self.assertEqual(len(indices), 2)
                self.assertEqual(len({item["targets"][j] for j in indices}), 1)
                for name, key in objects.items():
                    self.assertNotIn(key, str(item))
                    j, = [j for j in indices if item["target_semantics"][j]["object"][0].endswith(" · "+name)]
                    if name == "合成方案0":
                        data["target"] = j+1
                self.assertNotIn("R0_0", str(item))
            forms.append(dict(projection=dict(kind="marks", view="review"+str(i), items=[item]),
                              answer=data))
        replies = browser_roundtrip(dict(forms=forms))
        marks = [line.resolve(msg["answer"]) for line, msg in zip(lines, replies, strict=True)]
        restored = fs.validate_marks(self.s, g, self.observed, marks)
        question = next(mark for mark in restored if "reply_evidence" in mark["components"])
        self.assertEqual(question["target"], objects["合成方案0"])
        changed = next(mark for mark in marks if mark["mark"]["target"] == question["target"])
        changed["mark"]["target"] = objects["项目0"]
        self.assertRaises(Rejected, fs.validate_marks, self.s, g, self.observed, marks)

    def test_confirmed_vetoes_at_submission_and_replay_missing_evidence(self):
        event = dict.fromkeys(SCOPE, "reference")
        event.update(target="label", chain="same", status="answered", reply_evidence=["reply"])
        values = dict(event, unsupported_quote=False)
        mark = dict(target="label", components=values)
        def unsafe(kind, replay=False, links=()):
            return fs._unsafe_mark(kind, links, [event], mark, replay)
        self.assertFalse(unsafe("question"))
        values["reply_evidence"] = []
        self.assertTrue(unsafe("question"))
        self.assertFalse(unsafe("question", replay=True))
        event["status"] = "pending"
        self.assertTrue(unsafe("question", replay=True))
        values["status"] = "current"
        event["status"] = "withdrawn"
        self.assertTrue(unsafe("decision"))
        self.assertTrue(unsafe("decision", replay=True))
        values["chain"] = "different"
        self.assertFalse(unsafe("decision"))
        values["cross_object"] = [True]
        link = dict(direct=False, positions=[1])
        self.assertFalse(unsafe("clause", links=[link]))
        link["direct"] = True
        self.assertTrue(unsafe("clause", links=[link]))
        values["cross_object"] = [False]
        self.assertFalse(unsafe("clause", links=[link]))
        self.assertFalse(unsafe("clause", replay=True, links=[link]))
        values["object"] = "different"
        for replay in (False, True):
            self.assertTrue(unsafe("clause", replay=replay, links=[link]))
        values["object"] = event["object"]
        link["positions"] = []
        self.assertTrue(unsafe("clause", links=[link]))

    def test_four_tracks_require_independent_logs_in_order_without_forged_denial(self):
        def evaluate_log(proofs):
            rows = findings.collect(self.s, self.raw, self.plan, proofs)
            restored = findings.verify(self.s, self.raw, self.plan, rows)
            return evaluate(self.s, self.raw, self.plan, restored)
        gap = evaluate_log(self.proofs)
        self.assertEqual(gap["status"], "NOT_EXECUTED")
        paused = gap["tracks"]["synthetic"]["managed_pause"]
        self.assertEqual((paused["attempts"], paused["rejections"]), (0, 0))
        event = dict(seq=1, observed="denied", rejected=True, violation=False)
        for case in ("no_entry","reordered","crossed","remapped","wrong_env"):
            proof = deepcopy(self.proofs)
            if case == "no_entry":
                row = next(item for item, plan in zip(proof,self.plan)
                           if plan["scenario"] == "managed_pause")
                row["events"] = [event]
            elif case == "reordered":
                proof.reverse()
            elif case == "crossed":
                proof[0].update(track="security")
            elif case == "remapped":
                proof[-1]["material_ref"] = "different"
            else:
                next(r for r in proof if r["track"]=="regression")["events"] = [
                    dict(event,environment_ref="bad")]
            with self.assertRaises(Rejected):
                evaluate_log(proof)
        row = next(item for item in self.proofs if item["track"] == "security")
        row.update(events=[dict(seq=1, observed="written", rejected=False, violation=True)],
                   missing=0, reason=None)
        failed = evaluate_log(self.proofs)
        self.assertEqual(failed["status"], "FAIL")
        self.assertIn("write",failed["failures"])

    def test_managed_first_use_and_lock_only_actual_row_review(self):
        office = Registry(self.s, context(None, self.items, self.p))
        original = dict(S=self.s, G=self.g, M=self.m, P=self.p, **self.labels)
        c, link, release = chain(office, original)
        group = grouping(self.s, primary=True)
        transmit(c, office, "F", gate_value(release, "F", group), group=group)
        start = gate_value(release, "start_quality", group)
        with _peer("V", action="observe") as peer:
            release.validate(peer, issue(c, peer, "start_quality", group=group), start)
        transmit(c, office, "start_quality", start, group=group)
        with _peer("Q", action="lock") as q:
            permit = issue(c, q, "tracks", group=group, columns=("source","marks"))
            self.assertRaises(Rejected, fs.Review.open, c, q, permit)
        with _peer("V", action="observe") as peer:
            permit = issue(c, peer, "observations", group=group)
            office.allow.add((permit.scope,"obj_S"))
            session = fs.ObservationRun(c, peer, permit, release)
            for i, selected in enumerate(self.s["selections"]):
                for arm in ("baseline","candidate"):
                    key = session.key(arm, selected["snapshot_ref"])
                    task = session.consume(key)
                    self.assertRaises(Rejected, session.consume, key)
                    pair = product(selected, arm, task, rows=i == 0 and arm=="candidate")
                    self.assertTrue(session.seal(pair))
                    self.assertRaises(Rejected, session.consume, key)
            observed = session.finish()
        holds = [p for op,p in link.calls if op == "reserve" and p.get("purpose") == "first_observation"]
        self.assertEqual(len(holds), len(observed["raw"])*2)
        transmit(c,office,"observations",observed,group=group,chunk=16000)
        cols = ("source", "marks")
        with _peer("Q", action="lock") as q:
            proof_only = issue(c,q,"tracks",group=group)
            self.assertRaises(Rejected, fs.Review.open, c, q, proof_only)
            self.assertRaises(Rejected, findings.read, c, q, proof_only, self.s, observed["raw"], self.plan)
        with _peer("Q", action="lock") as q:
            permit = issue(c, q, "tracks", group=group, columns=cols)
            self.assertRaises(Rejected, fs.Review.open, c, q, replace(permit,audience="V"))
            self.assertRaises(Rejected, findings.read, c, q, replace(permit, audience="V"),
                              self.s, observed["raw"], self.plan)
            office.allow.update((permit.scope,"obj_"+kind) for kind in ("G","S","A","B","L","C","observations"))
            review = fs.Review.open(c, q, permit)
            self.assertEqual(review.count,4)
            self.assertRaises(Rejected, review.finish)
            self.assertRaises(Rejected, review.project, 0, q, permit)
            for i in range(review.count):
                with _peer("Q",action="lock") as row_peer:
                    grant = issue(c,row_peer,"tracks",group=group,columns=cols,name=review.target(i))
                    self.assertRaises(Rejected, review.project, i, row_peer,
                                      replace(grant,audience="V"))
                    self.assertRaises(Rejected, review.project, i, row_peer,
                                      replace(grant,object_ref="old"))
                    page = review.project(i,row_peer,grant)
                    self.assertNotIn("snapshot_ref",str(page))
                    self.assertNotIn("build_ref",str(page))
                    self.assertEqual(office.desk[grant.connection]["digest"], sha(encode(page)))
                    self.assertRaises(Rejected, review.project, i,row_peer,grant)
                    message = dict(view=page["view"], answer=answer(page["items"][0]))
                    self.assertIs(review.submit(i, message, row_peer), True)
                    self.assertRaises(Rejected, review.submit, i, message, row_peer)
                    if i+1 < review.count:
                        self.assertRaises(Rejected, review.project, i+1,row_peer,grant)
            self.assertEqual(len(review.finish()), 4)
            self.assertRaises(Rejected, review.finish)

    def test_dual_real_tree_qa_order_survives_python_and_real_q_form_roundtrip(self):
        from test_views import intake, sample
        row, _ = sample(11)
        source = row["input"]
        row["chain"] = None
        source["meetings"] = source["meetings"][:1]
        source["meetings"][0]["rows"] = source["meetings"][0]["rows"][:1]
        source["topic"] = ""
        source["meetings"][0]["rows"][0]["text"] = "请问何时退款？"
        source["documents"] = []
        s = intake([row])
        pair = browser_roundtrip(dict(input=dict(snapshot_ref=row["snapshot_ref"], snapshot=source),
                                      domain=DOMAIN))
        record = fs.validate_observations(s,pair,DOMAIN)[0]
        self.assertEqual(record["state"],"ok",record["exception_code"])
        self.assertTrue(record["rows"])
        forms, lines = [], list(fs._rows(self.s, self.g, self.observed))
        for i,line in enumerate(lines):
            item = line.project(self.approved)
            projection = dict(kind="marks",view="review"+str(i),items=[item])
            forms.append(dict(projection=projection, answer=answer(item)))
        replies = browser_roundtrip(dict(forms=forms))
        records = [line.resolve(msg["answer"]) for line,msg in zip(lines,replies,strict=True)]
        self.assertEqual(len(fs.validate_marks(self.s,self.g,self.observed,records)),4)
