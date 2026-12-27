import test_inventory
from copy import deepcopy
from functools import lru_cache
from random import Random
import unittest

from admission import allocation, verify
from discovery import Discovery
from gold import build
from wire import Rejected, encode, sha


def sample(n):
    """New synthetic W-format vectors, with only the anonymous material in S."""
    rows, chunks, events = [], [], []
    meetings = []
    for i in range(3):
        start = (10-i)*100_000
        speech = [dict(id=f"U{n}_{i}", speaker="S", start_ms=0, text="示例")]
        meetings.append(dict(id=f"M{n}_{i}", started_at=start, ended_at=start+50_000,
                             status="ended", source_mode="live", rows=speech if i else rows))
    doc = dict(id=f"D{n}", kb_id="K", family=f"F{n}", version="V1", filename="N",
               updated_at=100, enabled=True, status="ready", chunks=chunks)
    source = dict(topic="示例", timepoint=1_100_000, meetings=meetings, documents=[doc])
    row = dict(snapshot_ref=f"S{n}", input=source, group=f"G{n}", partition="holdout",
               reason="R", chain=f"C{n}", questions=[], diagnosed=False, exposed=False,
               revoked=False, replay_of=None)

    def append(kind, status, text, **extra):
        index = len(events)
        name = f"R{n}_{index}"
        rows.append(dict(id=name, speaker="T", start_ms=index*1000, text=text))
        p = dict(source=name, version=None, start=0, end=len(text))
        sem = dict(object=[p], action=[p], scope=[p], purpose=[p], lifecycle=[p],
                   version=[], unit=[], condition=[])
        if kind == "case":
            sep, then = text.index("，"), text.index("应")
            extra["criteria"] = dict(precondition=[dict(p, end=sep)],
                                     operation=[dict(p, start=sep+1, end=then)],
                                     expected=[dict(p, start=then)], evidence=[p])
        events.append(dict(id=f"E{n}_{index}", kind=kind, status=status, evidence=[p],
                           semantic=sem, **extra))

    for i in range(20):
        append("question", "pending" if i < 3 else "ordinary",
               f"项目{n}的合成方案{i}需要确认吗？", explicit=i < 3, reply_evidence=[])
    for i in range(20):
        name = f"D{n}_{i}"
        text = f"模拟规则{n}项目{i if i < 10 else i+1}限额为五。"
        chunks.append(dict(id=name, chunk_index=i, heading="规则", text=text))
        p = dict(source=name, version="V1", start=0, end=len(text))
        append("clause", "positive" if i < 10 else "negative", f"模拟规则{n}项目{i}限额改为七。",
               accepted=[[p]] if i < 10 else [], distractors=[] if i < 10 else [p],
               exclusion=None if i < 10 else "object")
    for i in range(3):
        append("case", "testable", f"已有权限{n}时，选择方案{i}应成功保存。")
    append("decision", "current", f"确认保留方案{n}。", related=[])
    return row, events


def proof(rows, links=()):
    sources = {}
    for row in rows:
        data = row["input"]
        ids = [v["id"] for v in data["meetings"]+data["documents"]]
        sources[row["snapshot_ref"]] = dict(source_refs=ids, digest=sha(encode(data)),
                                            copy_version="v1")
    return dict(mode="W", batch="bat", run="run", domain="synthetic", start=0, end=1_200_000,
                custody_ref="D1", fidelity_ref="V1", exclusions_ref="E1", delivery_ref="delivery",
                excluded=["known56", "zero_match"], sources=sources,
                allocation=allocation(rows, links), losses=[],
                reserves=[r["group"] for r in rows if r["partition"] == "reserve"])


def intake(rows, *, attestation=None, links=()):
    s = dict(batch="bat", run="run", lane="synthetic", selections=deepcopy(rows),
             links=list(links), proof=attestation or proof(rows, links))
    verify(s)
    return s


@lru_cache(maxsize=1)
def _fixture():
    samples = [sample(n) for n in range(10)]
    s = intake([row for row, _ in samples])
    d = Discovery(s, lambda role: "person" + role)
    for side in "AB":
        d.lock(side, [dict(snapshot_ref=row["snapshot_ref"],
                           events=[dict(event, id=side + event["id"]) for event in events])
                      for row, events in samples])
    d.align([item["id"] for item in d.compare()["groups"] if not item["reasons"]])
    d.resolve([])
    labels = d.labels()
    rng = Random(313)
    g, m = build(s, labels, allocate=lambda _: rng.randbytes(16).hex())
    return s, g, m, labels


def assembly():
    return deepcopy(_fixture())


from admission import coverage
from test_commit import Office as CommitOffice, environment, issue, transmit
from test_authority import _peer
from views import Ballot, Intake
from wire import require


class Office(CommitOffice):
    def __init__(self, rows, *, links=()):
        super().__init__()
        self.attestation = proof(rows, links)
        self.desk = {}
        self.data["groups"] = coverage(intake(rows, links=links))
        self.data["plan"]["origin"]["manifest"] = sha(encode(self.data["groups"]))
        templates, self.grants = self.grants, []
        for row in templates:
            if row["group_set"] != ["g1"]:
                continue
            for group, data in self.data["groups"].items():
                self.grants.append(dict(row, group_set=[group], source_set=data["sources"][:],
                                        grant_ref="grant" + str(len(self.grants)),
                                        copy_version=data["copy_version"],
                                        fields=row["fields"]+["source","events","marks","prompt","paper"]))

    def __call__(self, operation, **params):
        if operation == "current" and params["purpose"] == "desk":
            params.pop("purpose")
            return deepcopy(self.desk.setdefault(params["connection"], params))
        if operation == "current" and params["purpose"] == "intake":
            require(params["allocation_ref"] == self.attestation["allocation"])
            return deepcopy(self.attestation)
        return super().__call__(operation, **params)


def grouping(s, *, primary=False):
    groups = tuple(coverage(s, primary_only=primary))
    return groups[0] if len(groups) == 1 else groups


def _submitted(items):
    return [dict(key=row["key"], decision="verified") for row in items]


def response(items):
    return [dict(key=row["key"], events=[], empty=True, history=[]) for row in items]


def handoff(rows, *, links=(), vote=None):
    office = Office(rows, links=links)
    controller, _, link = environment(office)
    groups = grouping(intake(rows, links=links))
    cols = ("source","proof","version")
    with _peer("D", action="admit") as peer:
        grant = issue(controller, peer, "S", group=groups, columns=cols)
        view = Intake(controller, peer, grant, rows, links=links)
        card = view.open()
        s = view.submit(peer, dict(view=card["view"], answer=(vote or _submitted)(card["items"])))
    transmit(controller, office, "S", s, group=groups, columns=cols)
    return controller, office, s


def ballot(controller, office, s, peer):
    permit = issue(controller, peer, peer.role, group=grouping(s, primary=True),
                   columns=("source","events"))
    office.allow.add((permit.scope, "obj_S"))
    return Ballot(controller, peer, permit)


def browser_send(card, answer):
    from pathlib import Path
    import os
    import subprocess
    from wire import decode
    env = os.environ.copy()
    env["npm_config_offline"] = "true"
    shell = (Path(env["LOCALAPPDATA"]) / "ms-playwright/chromium_headless_shell-1228" /
             "chrome-headless-shell-win64/chrome-headless-shell.exe")
    env.setdefault("QA_CHROMIUM", str(shell))
    if not env.get("NODE_PATH"):
        root = subprocess.check_output(["npm.cmd", "root", "-g"], text=True, env=env).strip()
        env["NODE_PATH"] = str(Path(root) / "@playwright" / "cli" / "node_modules")
    result = subprocess.run(["node", str(Path(__file__).with_name("test_desk.cjs")), "--exchange"],
                            env=env, input=encode(dict(packet=card, answer=answer)), capture_output=True,
                            timeout=120, check=True)
    return decode(result.stdout)


def choices(rows, items):
    """Map known synthetic positions in the E driver. No answers seed the desk."""
    output, serial = [], 0
    for (row, events), item in zip(rows, items, strict=True):
        data = row["input"]
        parts = [v for owner in data["meetings"] + data["documents"]
                 for v in owner.get("rows", owner.get("chunks"))]
        sources = {p["id"]: (p["text"], token["key"])
                   for p, token in zip(parts, item["sources"], strict=True)}
        def local(value):
            if type(value) is list:
                return [local(v) for v in value]
            if type(value) is dict:
                if "source" in value:
                    text, key = sources[value["source"]]
                    def offset(n):
                        return len(text[:n].encode("utf-16-le"))//2
                    return dict(key=key, start=offset(value["start"]), end=offset(value["end"]))
                return {k: local(v) for k,v in value.items() if k != "id"}
            return value
        values = local(events)
        history = []
        for event in values:
            serial += 1
            history.append(dict(draft="d"+str(serial), revision=1, parent=0, event=event))
        output.append(dict(key=item["key"], events=values, empty=not events, history=history))
    return output


from forms import Sources
from stages import POLICY
from views import Session


def seed_history(c, role, ballot):
    """Synthetic fixtures only. Production drafts are generated by the editor."""
    from views import _bind_history
    refs = []
    for row in ballot["rows"]:
        changes = [dict(draft_ref=e["id"], revision=1, parent=0, event=e) for e in row["events"]]
        raw = encode(dict(actor=role, signer=ballot["signer"],
                          snapshot_ref=row["snapshot_ref"], empty=not changes, changes=changes))
        refs.append(c._records.journal.stage(raw,kind=role,category="draft"))
    _bind_history(c, role, ballot, refs)
    return refs


class ViewTests(unittest.TestCase):
    def test_e1_role_projection_and_direct_object_swap(self):
        row, events = sample(0)
        events = events[:1]
        c, office, s = handoff([row])
        # A real pair of primary locks. Later side stages use independent E-only
        # control envelopes here, not assertions about scoring or timing.
        views, replies = [], []
        for role in "AB":
            with _peer(role, action="lock") as peer:
                view = ballot(c, office, s, peer)
                card = view.open()
                self.assertEqual(card["kind"], "discover")
                for hidden in (b"snapshot_ref",b"person",b"proof",b"reserve",b"events",b"rule_id"):
                    self.assertNotIn(hidden, encode(card))
                keys = {p["key"] for item in card["items"] for p in item["sources"]}
                self.assertTrue(all(keys.isdisjoint(other) for other in views))
                views.append(keys)
                message = dict(view=card["view"], answer=choices([(row, events)],card["items"]))
                replies.append(message)
                if role == "B":
                    with _peer(role, action="lock") as foreign:
                        other = ballot(c, office, s, foreign)
                        second = other.open()
                        self.assertRaises(Rejected, other.submit, foreign, replies[0])
                        self.assertNotEqual(second["view"], replies[0]["view"])
                locked = view.submit(peer, message)
                self.assertRaises(Rejected, view.submit, peer, message)
                self.assertFalse(view._maps)
            transmit(c, office, role, locked, group="G0", columns=("source","events"))
            with _peer(role, action="lock") as peer:
                self.assertRaises(Rejected, ballot, c, office, s, peer)

        from alignment_ui import Work
        from test_freeze import work_peer
        for role,node in (("Q","L"),("C","C")):
            with _peer(role,action=POLICY[node][1]) as peer:
                permit = work_peer(c,office,peer,node,"G0","case")
                desk = Work(c,peer,permit)
                card = desk.open(peer,permit)
                self.assertEqual(desk.count, 1)
                self.assertNotIn(b"person",encode(card))
                if node=="L":
                    answer = dict(decision="challenge")
                else:
                    proposal = card["items"]["proposals"][0][0]
                    answer = dict(reason="evidence",disposition="resolved",
                                  events=[proposal],positions=proposal["evidence"])
                msg = dict(view=card["view"], answer=answer)
                desk.submit(peer,msg)
                self.assertRaises(Rejected,desk.submit,peer,msg)
            with _peer(role,action=POLICY[node][1]) as peer:
                permit = work_peer(c,office,peer,node,"G0","lock")
                original = desk.lock(peer,permit)
            transmit(c,office,node,original,group="G0")

    def test_e1_review_after_plan_and_only_the_current_reader_prompt(self):
        from test_freeze import through_plan, through_timing, fixture
        c, office, s = through_plan()
        with _peer("V", action="freeze") as peer:
            permit = issue(c, peer, "F", group=grouping(s,primary=True), columns=("count","version"))
            desk = Session(c, peer, permit, kind="inspect", target=permit.object_ref)
            data = [dict(count=len(row["sources"]), version=row["copy_version"])
                    for row in coverage(s, primary_only=True).values()]
            card = desk.open(data)
            self.assertTrue(all(item.keys() == {"key","version","count"} for item in card["items"]))
            self.assertRaises(Rejected, desk.open, data)
            msg = dict(view=card["view"], answer=[dict(key=row["key"]) for row in card["items"]])
            self.assertEqual(desk.consume(peer, msg), msg["answer"])
            self.assertRaises(Rejected, desk.consume, peer, msg)
        c, office, s = through_timing()
        _, _, _, _, items, _, plan = fixture()
        pair = plan["pairs"][0]
        current = items[pair["target"]]
        prompt = {key:current[key] for key in ("prompt","field_spec")}
        seen = set()
        for i, slot in enumerate(pair["slots"]):
            arm = pair["first"] if i==0 else ("candidate" if pair["first"]=="baseline" else "baseline")
            role = pair[arm+"_reader"]
            with _peer(role, action="answer") as peer:
                target = "slot_" + str(slot)
                permit = issue(c, peer, "timing_collected", name=target, group=pair["group"],
                               columns=("prompt",))
                gate = c._records.release
                budget = sum(row["cap_ms"] for row in plan["pairs"] for x in row["slots"] if x>=slot)
                release = gate.check("A19", remaining_ms=budget,slot=slot)
                c.w.call("reserve", purpose="slot", slot=slot, release=release, scope=permit.scope)
                desk = Session(c, peer, permit, kind="answer", target=target)
                self.assertRaises(Rejected, desk.open, current)
                card = desk.open(prompt)
                self.assertEqual(card["items"].keys(), {"prompt","field_spec"})
                self.assertNotIn(card["view"],seen)
                seen.add(card["view"])
                desk.close()
        self.assertEqual(len(seen),2)

    def test_e1_extra_fields_untrusted_actor_and_reused_view(self):
        row = sample(0)[0]
        c, office, s = handoff([row])
        with _peer("A", action="lock") as peer:
            grant = issue(c, peer, "A", group="G0")
            self.assertRaises(Rejected, Ballot, c, peer, grant)
        with _peer("A", action="lock") as peer:
            v = ballot(c, office, s, peer)
            card = v.open()
            self.assertRaises(Rejected, Session, c, peer, v._permit,
                              kind="align", target=v._permit.object_ref)
            answer = response(card["items"])
            answer[0]["suggestion"] = "private"
            self.assertRaises(Rejected, v.submit, peer, dict(view=card["view"], answer=answer))
            self.assertEqual(c.sequence, ("S",))

    def test_e2_source_provenance_reserve_and_closure(self):
        rows = [sample(n)[0] for n in range(2)]
        rows[1]["partition"] = "reserve"
        rows[1]["input"]["topic"] = "private_reserve"
        for change in [dict(mode="engineering"),dict(mode="B"),dict(domain="real"),
                       dict(losses=["G1"]),dict(allocation="old")]:
            self.assertRaises(Rejected, intake, rows, attestation=proof(rows) | change)
        transfer = proof(rows)
        transfer["sources"]["S1"]["digest"] = "old"
        self.assertRaises(Rejected, intake, rows, attestation=transfer)
        self.assertRaises(Rejected, intake, rows,
                          links=[dict(left="S0", right="S1", relation="related")])
        for key in ("family", "question", "chain"):
            dup = deepcopy(rows)
            if key == "family":
                dup[1]["input"]["documents"][0]["family"] = "F0"
            elif key == "question":
                dup[0]["questions"] = dup[1]["questions"] = ["same"]
            else:
                dup[1]["chain"] = "C0"
            self.assertRaises(Rejected, intake, dup)
        c, office, s = handoff(rows)
        self.assertEqual(set(coverage(s)), {"G0","G1"})
        with _peer("A",action="lock") as peer:
            card = ballot(c, office, s, peer).open()
            self.assertEqual(len(card["items"]), 1)
            self.assertNotIn(b"private_reserve",encode(card))
        office.attestation["sources"]["S0"]["copy_version"] = "other"
        with _peer("B",action="lock") as peer:
            self.assertRaises(Rejected, ballot, c, office, s, peer)
        self.assertTrue(c.guard.wait())
        self.assertEqual(c.guard.snapshot()["reason"], "contamination")

    def test_e2_missing_reserve_right_or_changed_content_closes_before_exposure(self):
        rows = [sample(0)[0], sample(1)[0]]
        rows[1]["partition"] = "reserve"
        for changed in ("reserve","source","origin"):
            office = Office(rows)
            data = deepcopy(rows)
            group = ("G0","G1")
            if changed == "reserve":
                group = "G0"
            elif changed == "source":
                data[0]["input"]["meetings"][0]["rows"][0]["text"] = "改过"
            else:
                office.attestation["delivery_ref"] = "other"
            c,_,_ = environment(office)
            with _peer(action="admit") as peer:
                p = issue(c,peer,"S",group=group,columns=("source","proof","version"))
                self.assertRaises(Rejected, Intake, c, peer, p, data)
            self.assertTrue(c.guard.wait())
            self.assertFalse(c.sequence)

    def test_e3_round_trips_emoji_repeated_text_and_cross_projection(self):
        row = sample(0)[0]
        row["input"]["meetings"][0]["rows"][0]["text"] = "🎋键键"
        parts = Sources(row)
        span = dict(source="R0_0",version=None,start=2,end=3)
        pos = parts.encode(span)
        self.assertEqual((pos["start"],pos["end"]), (3,4))
        self.assertEqual(parts.span(pos),span)
        for bad in [dict(start=1),dict(start=True),dict(end=3),dict(end=5),dict(source="id")]:
            self.assertRaises(Rejected, parts.span, pos | bad)
        self.assertRaises(Rejected, Sources(row).span, pos)

    def test_e3_clause_exclusion_is_a_reason_only_for_negatives(self):
        from calibration import spec
        row, events = sample(0)
        mapping = Sources(row)
        positive, negative = choices([(row, [events[20], events[30]])],
                                     [dict(key="local", sources=mapping.items)])[0]["events"]
        for why in spec("clause")["reasons"]:
            if why != "none":
                self.assertEqual(mapping.decode(dict(negative, exclusion=why), "event")["exclusion"], why)
            self.assertRaises(Rejected, mapping.decode, dict(positive, exclusion=why), "event")
        for why in (None, "", "none", "unknown", True):
            self.assertRaises(Rejected, mapping.decode, dict(negative, exclusion=why), "event")
        self.assertIsNone(mapping.decode(positive, "event")["exclusion"])

    def test_e3_complete_empty_and_incomplete_ballots(self):
        rows = [sample(0)[0],sample(1)[0]]
        c, office, s = handoff(rows)
        for fault in ("missing","implicit","swap","repeated"):
            with self.subTest(fault=fault), _peer("A",action="lock") as peer:
                desk = ballot(c, office, s, peer)
                card = desk.open()
                answers = response(card["items"])
                if fault == "missing":
                    answers.pop()
                elif fault == "implicit":
                    answers[0]["empty"] = False
                elif fault == "swap":
                    answers.reverse()
                else:
                    answers[1] = answers[0]
                self.assertRaises(Rejected, desk.submit, peer, dict(view=card["view"],answer=answers))
        with _peer("A",action="lock") as peer:
            desk = ballot(c,office,s,peer)
            card = desk.open()
            result = desk.submit(peer, dict(view=card["view"],answer=response(card["items"])))
            self.assertEqual([x["events"] for x in result["rows"]],[[],[]])

    def test_e3_audit_records_revisions_deletion_and_rejects_forks(self):
        from views import verify_history
        from wire import decode
        row, events = sample(0)
        c, office, s = handoff([row])
        for mode in ("missing","fork","resurrection","valid"):
            with self.subTest(mode=mode), _peer("A",action="lock") as peer:
                desk = ballot(c,office,s,peer)
                card = desk.open()
                answer = choices([(row,events[:1])],card["items"])
                history = answer[0]["history"]
                updated = dict(history[0]["event"],status="ordinary",explicit=False)
                history.append(dict(draft="d1",revision=2,parent=1,event=updated))
                history.append(dict(draft="d1",revision=3,parent=2,event=None))
                answer[0].update(events=[],empty=True)
                if mode == "missing":
                    history.pop()
                elif mode == "fork":
                    history[-1]["parent"] = 1
                elif mode == "resurrection":
                    history.append(dict(draft="d1",revision=4,parent=3,event=updated))
                msg = dict(view=card["view"],answer=answer)
                if mode != "valid":
                    self.assertRaises(Rejected,desk.submit,peer,msg)
                    continue
                locked = desk.submit(peer,msg)
                self.assertFalse(locked["rows"][0]["events"])
                body = decode(c._records.journal.audit(desk.history_refs[0]))
                self.assertEqual([change["parent"] for change in body["changes"]],[0,1,2])
                self.assertEqual(body["changes"][0]["event"]["status"],"pending")
                self.assertEqual(body["changes"][1]["event"]["status"],"ordinary")
                self.assertIsNone(body["changes"][2]["event"])
                self.assertEqual(verify_history(c,"A",locked,desk.history_refs)["signer"],"personA")
                self.assertRaises(Rejected,verify_history,c,"B",locked,desk.history_refs)
                self.assertRaises(Rejected,verify_history,c,"A",locked,[])

    def test_e3_paginate_s_over_wire_limit_and_revalidate_every_page(self):
        from views import IntakeBatch, BallotBatch, verify_history
        from wire import BUSINESS
        samples = [sample(i) for i in range(20)]
        for row,_ in samples:
            row["input"]["documents"][0]["chunks"][0]["text"] = "合"*590_000
        rows = [row for row,_ in samples]
        office = Office(rows)
        c, _, _ = environment(office)
        groups = tuple(office.data["groups"])
        for role,node in (("D","S"),("A","A")):
            cols = ("source","proof","version") if role=="D" else ("source","events")
            action = POLICY[node][1]
            with _peer(role,action=action) as peer:
                p = issue(c,peer,node,group=groups,columns=cols)
                if role=="D":
                    batch = IntakeBatch(c,peer,p,rows)
                else:
                    office.allow.add((p.scope,"obj_S"))
                    batch = BallotBatch(c,peer,p)
                self.assertRaises(Rejected,batch.lock,peer,p)
            size = 0
            for i in range(batch.count):
                with _peer(role,action=action) as peer:
                    p = issue(c,peer,node,name=f"page{i}",group=batch.group(i),columns=cols)
                    if i == 0:
                        with batch._serial:
                            self.assertRaises(Rejected,batch.open,peer,p)
                    card = batch.open(peer,p)
                    self.assertRaises(Rejected,batch.open,peer,p)
                    self.assertEqual(len(card["items"]),1)
                    size += len(encode(card))
                    reply = _submitted(card["items"]) if role=="D" else response(card["items"])
                    batch.submit(peer,dict(view=card["view"],answer=reply))
            self.assertGreater(size,BUSINESS)
            with _peer(role,action=action) as peer:
                p = issue(c,peer,node,group=groups,columns=cols)
                original = batch.lock(peer,p)
            if role=="D":
                self.assertRaises(Rejected,encode,original)
                self.assertEqual(len(original["selections"]),20)
            else:
                self.assertEqual(len(batch.history_refs),20)
                verify_history(c,role,original,batch.history_refs)
            transmit(c,office,node,original,group=groups,columns=cols,
                     chunk=8*1024**2 if node=="S" else None)
        self.assertEqual(c.sequence,("S","A"))

    def test_e3_offline_browser_to_original_seals(self):
        rows = [sample(0)]
        rows[0][1][30]["exclusion"] = "timepoint"
        originals = [row for row, _ in rows]
        office = Office(originals)
        c, _, _ = environment(office)
        cols = ("source","proof","version")
        with _peer(action="admit") as peer:
            permit = issue(c, peer, "S", group="G0", columns=cols)
            desk = Intake(c, peer, permit, originals)
            card = desk.open()
            s = desk.submit(peer,browser_send(card, _submitted(card["items"])))
        transmit(c, office, "S", s, group="G0", columns=cols)
        for role in "AB":
            with _peer(role,action="lock") as peer:
                desk = ballot(c,office,s,peer)
                card = desk.open()
                label = desk.submit(peer,browser_send(card,choices(rows,card["items"])))
                self.assertEqual(len(label["rows"][0]["events"]),44)
                self.assertIsNone(label["rows"][0]["events"][20]["exclusion"])
                self.assertEqual(label["rows"][0]["events"][30]["exclusion"], "timepoint")
            transmit(c,office,role,label,group="G0",columns=("source","events"))
        self.assertEqual(c.sequence, ("S","A","B"))


if __name__ == "__main__":
    unittest.main()
