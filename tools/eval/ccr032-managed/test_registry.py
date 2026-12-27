"""32-02 E only. No Windows account, client, connected pipe or external registry."""
from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

from channel import Handoff
from registry import Registry
from win_identity import Connection, PeerBinding, Process, ROLES
from wire import Rejected, frame, sha, unframe


def record(role="Q", stage="A18", action="lock", fields=("rows",), group="g1"):
    root = dict(batch="batch1", run="run1", purpose="verify", device_ref="device1",
                tool_ref="tool1", root_ref="root1", epoch=1, zone="UTC",
                mode="engineering", first_access=1000, expires=100000,
                retention=100000, status="active", approver_refs=["owner", "chief"])
    people = {r: "person"+r for r in ROLES}
    groups = {group: dict(sources=["src1", "src2"], copy_version="v1")}
    grants = [
        dict(grant_ref="grant1", batch=root["batch"], stage=stage,
             subject_ref=people[role], group_set=[group], source_set=[s],
             copy_version="v1", purpose=root["purpose"], fields=list(fields), actions=[action],
             device_ref=root["device_ref"], not_before=1000, expires=root["expires"],
             epoch=1, status="active", audiences=[role])
        for s in groups[group]["sources"]]
    return dict(root=root, roles=people, groups=groups, grants=grants)


ACCOUNTS = {r: "sid"+r for r in ROLES}


def connection(role="Q"):
    return Connection(
        "device1", "channel1",
        Process(1, 100, "work", "login1", "token1", 0, "host"),
        Process(2, 200, ACCOUNTS[role], "login2", "token2", 4, "desk"),
        4, "active", False, ACCOUNTS[role], "login2", True)


def binding(probe, role="Q", accounts=ACCOUNTS):
    return PeerBinding(probe, launch=connection(role), accounts=accounts,
                       subjects=record()["roles"], role=role, worker_sid="work")


def parts(request="req1", handoff="short1", action="lock", kind="quality_lock"):
    raw = frame(dict(kind=kind, rows=[]), business=True)
    return (frame(dict(schema="ccr032/1", request=request, action=action, handoff=handoff, seq=1)),
            frame(dict(request=request, kind=kind, length=len(raw)-4, sha256=sha(raw[4:]))), raw)


def issue(registry, peer=None, **options):
    if peer is None:
        peer = binding(connection)
    kw = dict(role="Q", stage="A18", action="lock", group="g1", fields=["rows"],
              kind="quality_lock", handoff="short1", request="req1")
    return Handoff(registry, peer, **(kw | options))


def registry(data):
    return Registry(lambda: data, lambda: 1000)


class PeerTests(TestCase):
    def test_e1_eight_subjects_and_immutable_roster(self):
        for role in ROLES:
            bound = binding(lambda: connection(role), role)
            self.assertEqual(bound(), "person"+role)
            self.assertEqual(bound.device_ref, "device1")
        for other in ("sidB", "work"):
            with self.assertRaises(Rejected):
                binding(connection, accounts=dict(ACCOUNTS, A=other))
        d = record()
        d["roles"]["X"] = d["roles"]["Y"]
        with self.assertRaises(Rejected):
            registry(d)

    def test_e1_client_or_worker_token_and_desktop_drift(self):
        c = connection()
        for attr, value in (("remote", True), ("desktop", "other"), ("active_session", 7),
                            ("device", "device2"), ("instance", "pipe2"),
                            ("pipe_logon", "other"), ("pipe_sid", "sidD"), ("reverted", False)):
            peer = binding(lambda: replace(c, **{attr: value}))
            with self.subTest(attr=attr), self.assertRaises(Rejected):
                peer()
        for end in ("client", "server"):
            for field, value in (("sid", "sidX"), ("created", 300), ("token", "other"),
                                 ("program", "other"), ("session", 6), ("logon", "other"),
                                 ("pid", 99), ("elevated", True)):
                current = c
                peer = binding(lambda: current)
                self.assertEqual(peer(), "personQ")
                current = replace(c, **{end: replace(getattr(c, end), **{field: value})})
                with self.subTest(end=end, field=field), self.assertRaises(Rejected):
                    peer()
                current = c
                with self.assertRaises(Rejected):
                    peer()

    def test_e1_no_self_assertion_or_real_lane(self):
        for peer in (binding(lambda: connection("A"), "A"), lambda: "personQ", lambda: "Q",
                     lambda: (_ for _ in ()).throw(OSError("private detail"))):
            with self.assertRaisesRegex(Rejected, "^DENIED$"):
                issue(registry(record()), peer)
        for mode in ("holdout", "rehearsal", "synthetic"):
            data = record()
            data["root"]["mode"] = mode
            with self.assertRaises(Rejected):
                registry(data)
        data = record()
        data["root"]["device_ref"] = "other"
        for grant in data["grants"]:
            grant["device_ref"] = "other"
        with self.assertRaises(Rejected):
            issue(registry(data), binding(connection))


class GrantTests(TestCase):
    def test_e2_both_sources_required(self):
        data = record()
        args = ("Q", "A18", "lock", "g1", ["rows"])
        approved = registry(data).authorize(*args)
        self.assertEqual(approved.sources, {"src1", "src2"})
        self.assertEqual(approved.expires, 100000)
        for key, value in (("source_set", ["third"]), ("group_set", ["g2"]), ("status", "stopped"),
                           ("purpose", "other"), ("actions", ["answer"]), ("not_before", 1001),
                           ("epoch", 2), ("epoch", True), ("device_ref", "device2"),
                           ("copy_version", "v0"), ("subject_ref", "personD"), ("expires", 1000),
                           ("fields", ["count"]), ("audiences", ["V"]), ("batch", "other")):
            changed = deepcopy(data)
            changed["grants"][1][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(Rejected, "^DENIED$"):
                registry(changed).authorize(*args)
        for bad in (data["grants"][:1], data["grants"] + data["grants"]):
            with self.assertRaises(Rejected):
                registry(dict(data, grants=bad)).authorize(*args)
        with self.assertRaises(Rejected):
            registry(data).authorize(*args, audience="V")

    def test_same_external_ref_cannot_redeem_different_scope(self):
        data = record()
        reg = registry(data)
        a = issue(reg)
        data["grants"][0]["fields"].append("summary")
        b = issue(reg, request="next", handoff="new")
        self.assertNotEqual(a.scope_ref, b.scope_ref)
        with self.assertRaises(Rejected):
            a.consume(*parts())

    def test_multiple_groups_share_one_snapshot_and_no_partial_group_authority(self):
        d = record()
        d["groups"]["g2"] = dict(sources=["src3"], copy_version="v2")
        d["grants"].append(dict(d["grants"][0], source_set=["src3"], group_set=["g2"],
                                copy_version="v2", expires=2500))
        reg = registry(d)
        args = ("Q", "A18", "lock", ("g2", "g1"), ["rows"])
        grant = reg.authorize(*args)
        self.assertEqual(grant.group, ("g1", "g2"))
        self.assertEqual(grant.sources, {"src1", "src2", "src3"})
        self.assertEqual(grant.expires, 2500)
        reg.reauthorize(grant)
        d["grants"].pop()
        with self.assertRaises(Rejected):
            reg.reauthorize(grant)
        with self.assertRaises(Rejected):
            reg.authorize(*args)

    def test_e2_no_directory_read_or_upgrade(self):
        for role, stage, action, field, allowed in (
                ("D", "A08", "preflight", "count", True),
                ("D", "A08", "preflight", "text", False),
                ("D", "A08", "admit", "text", False),
                ("Q", "A08", "preflight", "proof", False),
                ("D", "A11", "admit", "rows", False),
                ("X", "A19", "answer", "assignment", True),
                ("Q", "A19", "answer", "assignment", False),
                ("Q", "A20", "reconcile", "time", False),
                ("V", "A20", "reconcile", "time", True)):
            reg = registry(record(role, stage, action, [field]))
            args = (role, stage, action, "g1", [field])
            with self.subTest(stage=stage, field=field):
                if allowed:
                    self.assertEqual(reg.authorize(*args).role, role)
                else:
                    with self.assertRaises(Rejected):
                        reg.authorize(*args)

    def test_e2_time_and_sticky_root_failure(self):
        for reason in ("regression", "expiry", "rollover", "revoked", "offline"):
            state, now = record(), 1100
            reg = Registry(lambda: state, lambda: now)
            permit = reg.authorize("Q", "A18", "lock", "g1", ["rows"])
            if reason == "regression":
                now = 1099
            elif reason == "expiry":
                now = 100000
            elif reason == "rollover":
                state["root"]["epoch"] = 2
            elif reason == "revoked":
                state["root"]["status"] = "revoked"
            else:
                state = None
            with self.subTest(reason=reason), self.assertRaises(Rejected):
                reg.reauthorize(permit)
            now, state = 1200, record()
            with self.assertRaises(Rejected):
                reg.reauthorize(permit)

    def test_e2_day_31_and_shorter_grant(self):
        data = record()
        day = 86400000
        data["root"].update(retention=40*day, expires=60*day)
        for g in data["grants"]:
            g["expires"] = 35*day
        args = ("Q", "A18", "lock", "g1", ["rows"])
        self.assertEqual(registry(data).authorize(*args).expires, 30*day)
        data["grants"][1]["expires"] = day
        self.assertEqual(registry(data).authorize(*args).expires, day)


class ChannelTests(TestCase):
    def test_e3_valid_triplet_replay_and_recheck(self):
        data = record()
        reg = registry(data)
        handoff = issue(reg, binding(connection))
        self.assertTrue(handoff.bound_to(reg))
        self.assertFalse(handoff.bound_to(registry(data)))
        self.assertEqual(reg.current(), ("batch1", "run1", 1, "device1"))
        grant, payload = handoff.consume(*parts())
        self.assertEqual(payload, {"kind": "quality_lock", "rows": []})
        self.assertEqual(set(unframe(handoff.dispatch(grant, "view1", "payload1"))),
                         {"schema", "request", "view_ref", "seq", "payload_ref"})
        with self.assertRaises(Rejected):
            handoff.consume(*parts())
        with self.assertRaises(Rejected):
            handoff.dispatch(grant, "view2", "payload2")
        for kwargs in (dict(request="req2"), dict(handoff="short2")):
            with self.assertRaises(Rejected):
                issue(reg, **kwargs)
        data["grants"][0]["status"] = "revoked"
        with self.assertRaises(Rejected):
            handoff.recheck(grant)
        data["grants"][0]["status"] = "active"
        with self.assertRaises(Rejected):
            handoff.recheck(grant)

    def test_e3_cross_frame_and_control_injection(self):
        ctl, desc, raw = parts()
        def changed(data, **kwargs):
            return frame(dict(unframe(data), **kwargs))
        for triple in (
                (changed(ctl, seq=2), desc, raw), (changed(ctl, seq=True), desc, raw),
                (changed(ctl, role="Q"), desc, raw), (changed(ctl, action="answer"), desc, raw),
                (changed(ctl, handoff="short2"), desc, raw),
                (ctl, changed(desc, request="req2"), raw), (ctl, changed(desc, extra=1), raw),
                (ctl, changed(desc, kind="answers"), raw), (ctl, desc, raw[:-1]+b" "),
                (ctl, desc, raw+raw), (ctl, desc, None), (ctl, None, raw)):
            handoff = issue(registry(record()))
            with self.assertRaises(Rejected):
                handoff.consume(*triple)
            with self.assertRaises(Rejected):
                handoff.consume(ctl, desc, raw)
        for kw in (dict(lane="holdout"), dict(epoch=2), dict(kind="answers"), dict(group="g2")):
            data = changed(raw, **kw)
            d = changed(desc, sha256=sha(data[4:]), length=len(data)-4)
            with self.assertRaises(Rejected):
                issue(registry(record())).consume(ctl, d, data)

    def test_e3_handoff_fails_on_identity_change_between_frames(self):
        peers = iter([connection()] * 3 + [connection("A"), connection()])
        handoff = issue(registry(record()), peer=binding(lambda: next(peers)))
        with self.assertRaisesRegex(Rejected, "^DENIED$"):
            handoff.consume(*parts())
