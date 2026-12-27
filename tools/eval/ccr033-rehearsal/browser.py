"""No-content supervisor for one preassigned visible browser task.

The managed issuer starts each isolated Node worker suspended. Only its own
worker can launch Chromium, on an inherited private pipe in the same Job.
The supervisor never receives a document, answer or browser control handle.
"""
from functools import wraps
import re
from secrets import token_hex
from threading import Event, Lock, Thread

from guardian import Guardian
from handoff import Rpc
from inventory import VERSIONS, VIEWS
from wire import Rejected, encode, fields, ident, integer, require, sha

_QA = "28016df6864d302434c9231e1f9f1a8a7ecc512cb2fe3faabb2a36130b96bcf1"
_ROLES = {"observe": ["surface"], "timed": ["renderer", "answer"], "desk": ["desktop"]}
_DISPLAY = dict(width=1440, height=960, scale=1, zoom=100, dpi=96, locale="zh-CN",
                zone="Asia/Shanghai", motion="reduce", profile="cold")


def _check_plan(plan, context):
    fields(plan, "task slot owner job desktop mode display trees host windows closeMs")
    for key in ("task", "slot", "owner"):
        ident(plan[key])
    require(plan["job"] == context["job"] and plan["desktop"] == context["desktop"]
            and plan["trees"] == VIEWS and 0 < integer(plan["closeMs"]) <= 30000)
    display = fields(plan["display"], [*_DISPLAY, "screen", "fonts"])
    require(all(type(display[k]) is type(v) and display[k] == v for k, v in _DISPLAY.items()))
    require(ident(display["screen"]) and re.fullmatch("[0-9a-f]{64}", display["fonts"]))
    host = fields(plan["host"], "version executable inventory flavor playwright")
    require(host["flavor"] == "chromium-full" and host["playwright"] == VERSIONS["playwright"]
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", host["version"])
            and host["executable"] != _QA and
            all(re.fullmatch("[a-f0-9]{64}", host[k]) for k in ("executable", "inventory")))
    rows = plan["windows"]
    require(type(rows) is list and [r["kind"] for r in rows] == _ROLES[plan["mode"]])
    for row in rows:
        fields(row, "marker launch kind arm tempRef reservation")
        if row["kind"] in ("surface", "renderer"):
            require(row["arm"] in VIEWS)
        else:
            require(row["arm"] is None)
    for key in ("marker", "launch", "tempRef", "reservation"):
        require(len({ident(row[key]) for row in rows}) == len(rows))
    require([r["marker"] for r in rows] == context["windows"])


def _protect(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        if not self._gate.acquire(blocking=False):
            self._guardian.stop("browser")
            raise Rejected("CONFLICT")
        try:
            require(not self._ended and self._guardian.check())
            return method(self, *args, **kwargs)
        except Exception:
            self._ended = True
            self._guardian.stop("browser")
            raise Rejected("INCOMPLETE") from None
        finally:
            self._gate.release()
    return guarded


class Browser:
    """Runs alongside Guardian.run, never on its lease or interrupt loop."""

    def __init__(self, guardian, rpc):
        require(type(guardian) is Guardian and type(rpc) is Rpc, "DENIED")
        self._guardian, self._rpc, self._shield = guardian, rpc, guardian._shield
        self._gate = Lock()
        self._plan = self._pin = self._front = None
        self._instances = {}
        self._seen = set()
        self._ended = False

    def _request(self, action, **params):
        before = dict(domain=self._shield.domain)
        request = dict(schema="ccr032/1", witness="W1", operation="current", expected=before,
                       nonce=token_hex(16), fields=dict(purpose="browser", action=action,
                       job=self._shield.job, assignment=self._pin, **params))
        # A wedged drain or delayed marker must not hold up the supervisor.
        done, replies = Event(), []
        def query():
            try:
                replies.append(self._rpc.call(request))
            except Exception:
                pass
            finally:
                done.set()
        Thread(target=query, daemon=True).start()
        ms = self._plan["closeMs"] if action in ("drain", "cleared") else 30000
        require(done.wait(ms / 1000) and replies, "INCOMPLETE")
        reply = fields(replies[0], "schema witness request authority channel state result")
        require(reply["schema"] == request["schema"] and reply["witness"] == "W1"
                and reply["authority"] == "independent" and reply["channel"] == "live"
                and reply["request"] == sha(encode(request))
                and encode(reply["state"]) == encode(before), "DENIED")
        if action != "cleared":
            require(self._guardian.check())
        return reply["result"]

    @_protect
    def start(self):
        require(self._plan is None)
        plan = self._request("plan")
        _check_plan(plan, self._shield._context)
        self._plan, self._pin = plan, sha(encode(plan))
        for spec in plan["windows"]:
            require(self._guardian.start(spec["launch"], spec["kind"]) == spec["launch"])
        # All markers must exist, be bound to distinct actual process pairs
        # and still carry no projection before either can become foreground.
        report = fields(self._request("markers"), "assignment receipt windows pending")
        require(report["assignment"] == self._pin and ident(report["receipt"])
                and integer(report["pending"]) == 0 and type(report["windows"]) is list)
        pids = set()
        for item, spec in zip(report["windows"], plan["windows"], strict=True):
            fields(item, "window pid owner contained pipeline state")
            require(item["window"] == spec and item["contained"] == "before_start"
                    and item["state"] == "neutral" and item["pipeline"] == "private_pipe")
            for key in ("owner", "pid"):
                pid = integer(item[key], 1)
                require(pid < 2**32 and pid not in pids, "CONFLICT")
                pids.add(pid)
            self._instances[spec["marker"]] = item
        return tuple(self._instances)

    @_protect
    def focus(self, marker):
        instance = self._instances[ident(marker)]
        if self._front != marker:
            self._shield.show(marker)
        proof = self._shield.check(marker)
        result = fields(self._request("foreground", observation=proof["receipt"]),
                        "assignment receipt observation foreground instance actual display")
        require(result["assignment"] == self._pin and ident(result["receipt"])
                and result["observation"] == proof["receipt"] and result["foreground"] == marker
                and result["instance"] == instance and
                encode(result["display"]) == encode(self._plan["display"]), "DENIED")
        actual = self._plan["host"] | dict(tempRef=instance["window"]["tempRef"],
            visible=True, sandboxed=True, offline=True, emptyTemp=True, exclusive=True,
            protected=True, headless=False, debug=False, sharedProfile=False,
            environmentPath=False, persistent=False, external=False)
        fields(result["actual"], list(actual))
        require(all(type(result["actual"][k]) is type(v) and result["actual"][k] == v
                    for k, v in actual.items()), "DENIED")
        fresh = self._shield.check(marker)
        # The organization releases this marker only after the above evidence.
        ack = fields(self._request("release", observation=fresh["receipt"],
                                   measurement=result["receipt"]), "assignment marker receipt")
        require(ack["assignment"] == self._pin and ack["marker"] == marker and ident(ack["receipt"]))
        self._seen.add(marker)
        self._front = marker
        return ack["receipt"]

    @_protect
    def finish(self):
        require(self._front is not None and self._seen == self._instances.keys(), "INCOMPLETE")
        self._shield.check(self._front)
        drained = fields(self._request("drain"), "assignment receipt contexts windows pending")
        require(drained["assignment"] == self._pin and ident(drained["receipt"])
                and all(integer(drained[k]) == 0 for k in ("contexts", "windows", "pending")))
        clear = self._guardian.finish()
        totals = "contexts windows handles processes caches pending late".split()
        report = fields(self._request("cleared", retirement=clear["receipt"],
                                      drained=drained["receipt"]),
                        ["assignment", "retirement", "receipt", "temps", *totals])
        require(report["assignment"] == self._pin and report["retirement"] == clear["receipt"]
                and report["temps"] == [v["tempRef"] for v in self._plan["windows"]]
                and all(integer(report[key]) == 0 for key in totals), "INCOMPLETE")
        self._ended = True
        return ident(report["receipt"])
