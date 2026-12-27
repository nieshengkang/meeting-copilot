import test_inventory
import unittest
from copy import deepcopy

from approvals import CHIEF, PARTIES, SUBMITTERS
from authority import Authority
from stages import ORDER, POLICY, PARENTS, _CONTROL
from test_peer import peer_session
from test_witness import Replay
from wire import Rejected, encode, require, sha
from witness import Witness


NOW = 1_800_000_000_000
START, END = NOW - 500, NOW + 86_400_000
DOMAIN = dict(batch="bat", run="run", epoch=1, startup=1, version=1, device_ref="dev")
BODY = sha(b"synthetic-object")


def _parents(kind):
    return [dict(id=p, sha256=sha(p.encode())) for p in PARENTS[kind] + _CONTROL[kind]]


def _peer(role="D", **args):
    return peer_session(**(dict(subject="person" + role, role=role, batch="bat",
                                run="run", epoch=1, device_ref="dev", action="admit") | args))


class Management:
    """E-only external control transport fixture. No management fallback in the client."""
    def __init__(self):
        self.domain = DOMAIN.copy()
        self.ticket = None
        self.receipts = []
        self.page_size = 32
        self.blocked = set()
        self.grants = []
        groups = dict(g1=dict(sources=["src1", "src2"], copy_version="v1"),
                      g2=dict(sources=["src3"], copy_version="v2"))
        root = dict(batch="bat", run="run", epoch=1, device_ref="dev", tool_ref="tool",
                    mode="W", purpose="rehearsal", root_ref="work", zone="UTC",
                    first_access=START, expires=END, retention=END, status="active",
                    approver_refs=["owner", "chief"])
        plan = dict(scope="05.5", profile="full", prefix=list(ORDER), approval_ref="full",
                    baseline_ref="build", registration_ref="reg", startup=1, version=1,
                    cleanup_ref="exit", cleanup_until=END, not_before=START, expires=END,
                    qualification_ref="blind",
                    origin=dict(mode="W", lane="synthetic", batch="bat", run="run",
                                delivery_ref="delivery", manifest=sha(encode(groups))),
                    approvers=dict(rights="owner", chief="chief", manager="manager",
                                   reviewer="external"),
                    review=dict(scope="05.4", reviewer_ref="external", review_ref="early",
                                batch="pilot", run="pilotRun", decision="accepted"))
        roles = {r: "person" + r for r in "DABCXYQV"}
        self.data = dict(root=root, roles=roles, plan=plan, groups=groups)
        for stage, action in sorted(set(POLICY.values()) |
                                    {(k, "preflight") for k in ("A07", "A08", "A09", "A10", "A12")}):
            for role, subject in roles.items():
                for group, row in groups.items():
                    self.grants.append(dict(
                        grant_ref="grant" + str(len(self.grants)), stage=stage, batch="bat",
                        subject_ref=subject, group_set=[group], source_set=list(row["sources"]),
                        copy_version=row["copy_version"], purpose="rehearsal", actions=[action],
                        fields=["proof", "inventory", "count", "version"], audiences=[role],
                        device_ref="dev", not_before=START, expires=END, epoch=1, status="active"))

    def pilot(self, prefix=(), profile="pilot"):
        self.data["plan"].update(scope="05.3", profile=profile, prefix=list(prefix), review=None,
                                 qualification_ref="blind" if prefix else None)

    def __call__(self, operation, **params):
        if operation == "current" and params["purpose"] == "registration":
            return self.data
        if operation == "current" and params["purpose"] == "permission":
            request = params["request"]
            start, end = params["offset"], params["offset"] + self.page_size
            rows = [g for g in self.grants
                    if g["subject_ref"] == request["subject_ref"]
                    and g["stage"] == request["stage"] and request["action"] in g["actions"]
                    and set(g["group_set"]) & set(request["groups"])
                    and request["kind"] not in self.blocked]
            return dict(pin=sha(encode(self.data)), offset=start,
                        manifest=sha(encode(dict(grants=rows))),
                        grants=rows[start:end], more=end < len(rows))
        if operation == "confirm":
            return dict(ticket=self.ticket, receipts=self.receipts)
        require(operation in ("begin", "stop", "dispose", "inventory"))
        return {}

    def issue(self, permit, stage_no, parents, content_ref):
        kind = permit.kind
        request = dict(**self.domain, stage_no=stage_no, scope_ref=permit.scope,
                       action=permit.action, stage=permit.stage, kind=kind, parents=parents,
                       audience=permit.audience, subject_ref=permit.subject_ref,
                       content_ref=content_ref)
        signatory = "chief" if kind in CHIEF else "rights"
        signers = self.data["roles"] | self.data["plan"]["approvers"]
        self.ticket = dict(ticket_ref=f"ticket_{stage_no}", stage_no=stage_no,
                           batch=permit.batch, run=permit.run, action=permit.action,
                           scope_ref=permit.scope, epoch=permit.epoch, parents=deepcopy(parents),
                           valid_from=START, expires=END, approver_refs=[signers[signatory]],
                           use_limit=1)
        self.receipts = [
            dict(receipt_ref=f"receipt_{stage_no}_{i}", signer=role, subject_ref=signers[role],
                 ordinal=i, decision="approved", request_hash=sha(encode(request)),
                 ticket_hash=sha(encode(self.ticket)), approved_at=NOW - 100 + i, expires=END)
            for i, role in enumerate((*PARTIES.get(kind, ()), signatory), 1)
        ]
        return self.ticket["ticket_ref"]


def _start(mgmt, *, scope="05.5", tool_ref="tool", error_ms=0):
    link = Replay(mgmt)
    link.error_ms = error_ms
    witness = Witness(link, counter=link.counter)
    witness.call("begin", launch="launch")
    stopped = []
    authority = Authority(witness, scope=scope, tool_ref=tool_ref, stop=stopped.append)
    return authority, link, stopped


def _grant(mgmt, group):
    return next(g for g in mgmt.grants if g["subject_ref"] == "personD" and
                g["stage"] == "A13" and group in g["group_set"])


def _authorize(authority, peer, kind="S", group="g1", **options):
    return authority.authorize(peer, *POLICY[kind], group, ["proof"], kind=kind, **options)


class AuthorityTests(unittest.TestCase):
    def test_floor_registry_and_no_training_or_engineering_substitution(self):
        mgmt = Management()
        auth, _, _ = _start(mgmt)
        self.assertEqual(auth.current(), ("bat", "run", 1, "dev"))
        self.assertRaises(Rejected, _start, mgmt, tool_ref="other")
        self.assertRaises(Rejected, _start, mgmt, scope="05.3")
        self.assertRaises(Rejected, _start, mgmt, scope="A04")
        for key, change in [
            ("root", dict(status="stopped")), ("root", dict(mode="engineering")),
            ("root", dict(mode="B")), ("root", dict(purpose="training")),
            ("root", dict(run="old")), ("root", dict(batch="other")),
            ("root", dict(device_ref="other")), ("root", dict(epoch=True)),
            ("root", dict(first_access=NOW + 1)), ("root", dict(approver_refs=["personV"])),
            ("plan", dict(cleanup_ref=None)), ("plan", dict(cleanup_until=NOW)),
            ("plan", dict(startup=2)), ("plan", dict(version=2)),
            ("plan", dict(qualification_ref=None)), ("plan", dict(review=None)),
            ("plan", dict(scope="A04")), ("plan", dict(prefix=list(ORDER[1:]))),
            ("roles", dict(D="personQ")), ("roles", dict(A="manager")),
            ("roles", dict(V="external")), ("roles", dict(B="owner")),
        ]:
            with self.subTest(key=key, change=change):
                other = Management()
                other.data[key].update(change)
                self.assertRaises(Rejected, _start, other)
        for subkey, change in [
            ("origin", dict(mode="E")), ("origin", dict(run="old")),
            ("origin", dict(lane="real")), ("origin", dict(manifest="relabel")),
            ("review", dict(batch="bat")), ("review", dict(reviewer_ref="personV")),
            ("review", dict(decision="rejected")), ("review", dict(scope="05.3")),
        ]:
            with self.subTest(change=change):
                other = Management()
                other.data["plan"][subkey].update(change)
                self.assertRaises(Rejected, _start, other)

    def test_pilot_prefix_and_qualification_are_not_full_run_receipts(self):
        mgmt = Management()
        mgmt.pilot(["S", "B"])
        auth, _, _ = _start(mgmt, scope="05.3")
        with _peer("B", action="lock") as peer:
            self.assertEqual(_authorize(auth, peer, "B").role, "B")
        with _peer("A", action="lock") as peer:
            self.assertRaises(Rejected, _authorize, auth, peer, "A")
        self.assertRaises(Rejected, _start, mgmt)
        for prefix in (["B"], ["S", "B", "L"], ["S", "S"], list(ORDER)):
            mgmt.pilot(prefix)
            self.assertRaises(Rejected, _start, mgmt, scope="05.3")
        mgmt.pilot(profile="qualification")
        qual, _, _ = _start(mgmt, scope="05.3")
        with _peer("Q", action="lock") as peer:
            p = qual.authorize(peer, "A18", "lock", "g1", ["proof"], kind="qualify_quality")
            self.assertRaises(Rejected, _authorize, qual, peer, "tracks")
            self.assertRaises(Rejected, qual.confirm, peer, p, p.kind, stage_no=1,
                              parents=[], content_ref=BODY)

    def test_registration_change_closes_even_if_previous_bytes_return(self):
        mgmt = Management()
        auth, _, stopped = _start(mgmt)
        mgmt.data["plan"]["approval_ref"] = "new"
        self.assertRaises(Rejected, auth.current)
        mgmt.data["plan"]["approval_ref"] = "full"
        self.assertRaises(Rejected, auth.current)
        self.assertEqual(stopped, ["authority"])

    def test_per_group_and_per_source_no_union(self):
        with _peer() as peer:
            mgmt = Management()
            mgmt.page_size = 1
            auth, _, _ = _start(mgmt)
            groups = ("g2", "g1")
            p = _authorize(auth, peer, group=groups)
            self.assertEqual(p.groups, ("g1", "g2"))
            self.assertEqual(p.sources, {"src1", "src2", "src3"})
            roles, enrolled = mgmt.data["roles"], mgmt.data["groups"]
            self.assertTrue(auth.check_roster(roles, enrolled, permit=p))
            self.assertTrue(auth.check_roster(roles, enrolled))
            self.assertRaises(Rejected, auth.check_roster, roles, {"g1": enrolled["g1"]}, permit=p)
            self.assertRaises(Rejected, auth.check_roster, {}, enrolled)
            swapped = deepcopy(enrolled)
            swapped["g1"]["sources"], swapped["g2"]["sources"] = ["src3"], ["src1", "src2"]
            self.assertRaises(Rejected, auth.check_roster, roles, swapped)
            one, two = _grant(mgmt, "g1"), _grant(mgmt, "g2")
            one["source_set"], two["source_set"] = ["src3"], ["src1", "src2"]
            with _peer() as new_peer:
                self.assertRaises(Rejected, _authorize, auth, new_peer, group=groups)
            two["source_set"], one["source_set"] = ["src3"], ["src1"]
            with _peer() as new_peer:
                self.assertRaises(Rejected, _authorize, auth, new_peer, group=groups)
            mgmt.grants.append(dict(one, grant_ref="separate", source_set=["src2"],
                                    expires=END - 30))
            with _peer() as new_peer:
                self.assertEqual(_authorize(auth, new_peer, group=groups).expires, END - 30)
            mgmt.grants[-1]["fields"] = ["count"]
            with _peer() as new_peer:
                self.assertRaises(Rejected, _authorize, auth, new_peer, group=groups)
            mgmt.grants[-1].update(fields=["proof"], source_set=["src1", "src2"])
            with _peer() as new_peer:
                self.assertRaises(Rejected, _authorize, auth, new_peer, group=groups)

    def test_time_interval_and_live_permission_drift(self):
        for change in [
            dict(subject_ref="personA"), dict(epoch=2), dict(batch="bb"),
            dict(purpose="training"), dict(device_ref="elsewhere"), dict(fields=["version"]),
            dict(audiences=["Q"]), dict(actions=["lock"]), dict(copy_version="v2"),
            dict(status="revoked"), dict(not_before=NOW - 4), dict(expires=NOW + 5),
            dict(fields=["proof"]),
        ]:
            with self.subTest(change=change), _peer() as peer:
                mgmt = Management()
                auth, _, stopped = _start(mgmt, error_ms=5)
                row = _grant(mgmt, "g1")
                old = row.copy()
                p = _authorize(auth, peer)
                row.update(change)
                self.assertRaises(Rejected, auth.reauthorize, peer, p)
                row.update(old)
                self.assertRaises(Rejected, auth.reauthorize, peer, p)
                with _peer() as other:
                    self.assertRaises(Rejected, _authorize, auth, other)
                self.assertEqual(stopped, ["authority"])

    def test_initial_denial_is_local_live_right_loss_is_terminal(self):
        for path in ("authorize", "roster", "recheck"):
            with self.subTest(path=path), _peer() as peer:
                mgmt = Management()
                auth, _, stopped = _start(mgmt)
                mgmt.blocked.add("S")
                self.assertRaises(Rejected, _authorize, auth, peer)
                self.assertFalse(stopped)
                mgmt.blocked.clear()
                permit = _authorize(auth, peer)
                mgmt.blocked.add("S")
                if path == "authorize":
                    self.assertRaises(Rejected, _authorize, auth, peer)
                elif path == "roster":
                    self.assertRaises(Rejected, auth.check_roster, None,
                                      {"g1": mgmt.data["groups"]["g1"]}, permit=permit)
                else:
                    self.assertRaises(Rejected, auth.reauthorize, peer, permit)
                mgmt.blocked.clear()
                self.assertRaises(Rejected, auth.current)
                self.assertEqual(stopped, ["authority"])

    def test_unapproved_submission_does_not_stop_an_entire_run(self):
        mgmt = Management()
        auth, _, stopped = _start(mgmt)
        with _peer() as peer:
            p = _authorize(auth, peer)
            opts = dict(stage_no=1, parents=[], content_ref=BODY)
            self.assertRaises(Rejected, auth.confirm, peer, p, "S", **opts)
            self.assertEqual(stopped, [])
            mgmt.issue(p, **opts)
            auth.confirm(peer, p, "S", **opts)
            self.assertEqual(stopped, [])
            mgmt.receipts[-1]["decision"] = "revoked"
            self.assertRaises(Rejected, auth.confirm, peer, p, "S", **opts)
            self.assertEqual(stopped, ["authority"])

    def test_subject_and_action_and_object_are_bound(self):
        auth, _, _ = _start(Management())
        for mismatch in [dict(subject="personQ"), dict(role="A"), dict(action="observe"),
                         dict(epoch=2), dict(batch="other"), dict(device_ref="other")]:
            with self.subTest(mismatch=mismatch), _peer(**mismatch) as peer:
                self.assertRaises(Rejected, _authorize, auth, peer)
        with _peer("X", action="answer") as peer:
            self.assertRaises(Rejected, _authorize, auth, peer, "timing_collected")
            p = _authorize(auth, peer, "timing_collected", object_ref="slot1")
            self.assertRaises(Rejected, auth.confirm, peer, p, p.kind, stage_no=15,
                              parents=_parents(p.kind), content_ref=BODY)
            self.assertRaises(Rejected, _authorize, auth, peer, "timing_collected",
                              object_ref="slot2")
            with _peer("X", action="answer") as next_peer:
                q = _authorize(auth, next_peer, "timing_collected", object_ref="slot2")
                self.assertNotEqual(p.scope, q.scope)
        closed_peer, closed_permit = peer, p
        self.assertRaises(Rejected, _authorize, auth, "X")
        with _peer(action="preflight") as peer:
            p = auth.authorize(peer, "A07", "preflight", "g1", ["proof"])
            self.assertEqual(p.kind, "preflight")
            self.assertRaises(Rejected, auth.authorize, peer, "A11", "preflight", "g1", ["proof"])
            self.assertRaises(Rejected, auth.authorize, peer, "A07", "preflight", "g1", ["body"])
        self.assertRaises(Rejected, auth.reauthorize, closed_peer, closed_permit)
        self.assertRaises(Rejected, auth.current)

    def test_twenty_nodes_and_independent_approvals(self):
        mgmt = Management()
        auth, _, _ = _start(mgmt)
        self.assertEqual(set(SUBMITTERS), set(ORDER))
        for i, kind in enumerate(ORDER, 1):
            with self.subTest(kind=kind), _peer(SUBMITTERS[kind][0], action=POLICY[kind][1]) as peer:
                permit = _authorize(auth, peer, kind)
                parents = _parents(kind)
                mgmt.issue(permit, i, parents, BODY)
                approval = auth.confirm(peer, permit, kind, stage_no=i, parents=parents,
                                        content_ref=BODY)
                self.assertEqual(approval.ticket, mgmt.ticket)
                approval.ticket["ticket_ref"] = "other"
                approval.receipts.clear()
                self.assertEqual(approval.receipts, mgmt.receipts)
                self.assertEqual(auth.reconfirm(peer, permit, approval), approval)
                self.assertEqual(approval.receipts[-1]["signer"],
                                 "chief" if kind in CHIEF else "rights")

    def test_freeze_cannot_sign_for_another_role_or_use_changed_material(self):
        mgmt = Management()
        auth, _, _ = _start(mgmt)
        with _peer("D", action="freeze") as peer:
            p = _authorize(auth, peer, "F")
            self.assertRaises(Rejected, auth.confirm, peer, p, "F", stage_no=9,
                              parents=_parents("F"), content_ref=BODY)
        parents = _parents("F")
        options = dict(stage_no=9, parents=parents, content_ref=BODY)
        changes = {
            "request": [
                dict(stage_no=10), dict(stage_no=True), dict(audience="D"),
                dict(content_ref=sha(b"another")), dict(parents=list(reversed(parents))),
            ],
            "ticket": [
                dict(ticket_ref="other"), dict(scope_ref="other"), dict(action="observe"),
                dict(parents=list(reversed(parents))), dict(epoch=2), dict(use_limit=2),
                dict(stage_no=10), dict(approver_refs=["personV"]), dict(approved=True),
                dict(expires=NOW), dict(valid_from=NOW+1),
            ],
            "receipt": [
                dict(subject_ref="personV"), dict(signer="rights"), dict(ordinal=0),
                dict(approved_at=NOW+1), dict(expires=NOW), dict(decision="revoked"),
                dict(request_hash="old"), dict(ticket_hash="changed"),
            ],
            "missing": ["ticket", "receipt"],
        }
        # Each invalidation is an independent run. An already retired handoff
        # must not mask subsequent receipt-validation regressions.
        for target, cases in changes.items():
            for change in cases:
                with self.subTest(target=target, change=change), _peer("V", action="freeze") as peer:
                    mgmt = Management()
                    auth, _, _ = _start(mgmt)
                    p = _authorize(auth, peer, "F")
                    ref = mgmt.issue(p, 9, parents, BODY)
                    approval = auth.confirm(peer, p, "F", ref, **options)
                    self.assertEqual([r["signer"] for r in approval.receipts],
                                     ["D", "Q", "V", "chief"])
                    if target == "request":
                        self.assertRaises(Rejected, auth.confirm, peer, p, "F", ref,
                                          **(options | change))
                        continue
                    if target == "ticket":
                        mgmt.ticket.update(change)
                    elif target == "receipt":
                        mgmt.receipts[-1].update(change)
                    elif change == "ticket":
                        mgmt.ticket = None
                    else:
                        mgmt.receipts.pop(0)
                    self.assertRaises(Rejected, auth.reconfirm, peer, p, approval)

    def test_rejected_signoff_cannot_revive_by_restoring_bytes_or_reconnecting(self):
        for change in [dict(decision="revoked"), dict(expires=END-1)]:
            with self.subTest(change=change), _peer("V", action="freeze") as peer:
                mgmt = Management()
                auth, _, stopped = _start(mgmt)
                p = _authorize(auth, peer, "F")
                options = dict(stage_no=9, parents=_parents("F"), content_ref=BODY)
                ref = mgmt.issue(p, **options)
                approval = auth.confirm(peer, p, "F", ref, **options)
                mgmt.receipts[1].update(change)
                self.assertRaises(Rejected, auth.reconfirm, peer, p, approval)
                mgmt.receipts = approval.receipts
                self.assertRaises(Rejected, auth.reconfirm, peer, p, approval)
                self.assertRaises(Rejected, auth.confirm, peer, p, "F", ref, **options)
                self.assertRaises(Rejected, auth.reauthorize, peer, p)
                with _peer("V", action="freeze") as other:
                    self.assertRaises(Rejected, _authorize, auth, other, "F")
                self.assertRaises(Rejected, auth.current)
                self.assertEqual(stopped, ["authority"])

    def test_late_revocation_while_fetching_signoff(self):
        mgmt = Management()
        auth, link, _ = _start(mgmt)
        with _peer() as peer:
            p = _authorize(auth, peer)
            mgmt.issue(p, 1, [], BODY)
            approval = auth.confirm(peer, p, "S", stage_no=1, parents=[], content_ref=BODY)
            def revoke(op, _reply):
                if op == "confirm":
                    _grant(mgmt, "g1")["status"] = "revoked"
            link.mutate = revoke
            self.assertRaises(Rejected, auth.reconfirm, peer, p, approval)

    def test_mixed_grant_pages_and_tampered_page_content_are_rejected(self):
        mgmt = Management()
        mgmt.page_size = 1
        auth, link, _ = _start(mgmt)
        def change_page(op, reply):
            page = reply["result"]
            if op == "current" and page.get("offset") == 1:
                page.update(manifest="0" * 64)
        link.mutate = change_page
        with _peer() as peer:
            self.assertRaises(Rejected, _authorize, auth, peer, group=("g1", "g2"))
        def change_grant(op, reply):
            page = reply["result"]
            if op == "current" and "grants" in page:
                page["grants"][0]["expires"] -= 1
        link.mutate = change_grant
        with _peer() as peer:
            self.assertRaises(Rejected, _authorize, auth, peer)

    def test_lost_management_is_not_a_cache(self):
        mgmt = Management()
        auth, link, stopped = _start(mgmt)
        with _peer() as peer:
            p = _authorize(auth, peer)
            link.handler = None
            self.assertRaises(Rejected, auth.reauthorize, peer, p)
            link.handler = mgmt
            self.assertRaises(Rejected, auth.reauthorize, peer, p)
            self.assertEqual(stopped, ["authority"])


if __name__ == "__main__":
    unittest.main()
