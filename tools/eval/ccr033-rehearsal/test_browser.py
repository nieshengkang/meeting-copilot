import test_inventory

from contextlib import contextmanager
from copy import deepcopy
from threading import Event
import unittest

from browser import Browser
from inventory import VIEWS
from test_guardian import GuardProvider, rpc
from wire import Rejected, require


class Supervisor:
    """E replay of management RPC and individual Job/desktop OS calls only."""

    def __init__(self, mode="timed"):
        self.env = GuardProvider()
        self.commands = []
        self.change = None
        host = dict(flavor="chromium-full", playwright="1.66.0-alpha-2026-11-18",
                    version="130.0.0.1", executable="a"*64, inventory="b"*64)
        display = dict(width=1440, height=960, scale=1, zoom=100, dpi=96,
                       locale="zh-CN", zone="Asia/Shanghai", motion="reduce",
                       profile="cold", screen="screen", fonts="e"*64)
        roles = {"timed": ("renderer", "answer"), "observe": ("surface",), "desk": ("desktop",)}
        windows = [dict(marker=name, launch=role, kind=role, tempRef="tmp"+name,
                        reservation="held"+name, arm="baseline" if i == 0 and mode != "desk" else None)
                   for i, (name, role) in enumerate(zip(("left", "right"), roles[mode]))]
        self.plan = dict(task="task", slot="slot", owner="holder", job="job", desktop="desk",
                         mode=mode, display=display, trees=VIEWS.copy(), host=host,
                         windows=windows, closeMs=500)
        bind = self.env.site.bind
        self.env.site.bind = lambda domain: bind(domain, windows=[r["marker"] for r in windows])
        self.instances = [dict(window=row, pid=100+i, owner=200+i, contained="before_start",
                               pipeline="private_pipe", state="neutral")
                          for i, row in enumerate(windows)]

    def handler(self, purpose, action, job, assignment, **kw):
        require(purpose == "browser" and job == "job")
        self.commands.append(action)
        out = dict(assignment=assignment, receipt="m" + str(len(self.commands)))
        if action == "plan":
            out = deepcopy(self.plan)
        elif action == "markers":
            require(self.env.jobs.assigned and self.env.jobs.resumed)
            out.update(windows=deepcopy(self.instances), pending=0)
        elif action == "foreground":
            marker = self.env.site.front
            item = next(item for item in self.instances if item["window"]["marker"] == marker)
            actual = self.plan["host"] | dict(tempRef=item["window"]["tempRef"],
                visible=True, sandboxed=True, offline=True, emptyTemp=True, exclusive=True,
                protected=True, headless=False, debug=False, sharedProfile=False,
                environmentPath=False, persistent=False, external=False)
            out.update(assignment=assignment, observation=kw["observation"], foreground=marker,
                       instance=deepcopy(item), actual=actual, display=self.plan["display"].copy())
        elif action == "release":
            require(self.commands[-2] == "foreground")
            out.update(marker=self.env.site.front)
        elif action == "drain":
            out.update(contexts=0, windows=0, pending=0)
        elif action == "cleared":
            require(self.env.jobs.killed and self.env.site.isolated.is_set())
            out.update(retirement=kw["retirement"], contexts=0, windows=0, handles=0,
                       processes=0, caches=0, pending=0, late=0,
                       temps=[v["tempRef"] for v in self.plan["windows"]])
        if self.change:
            self.change(action, out)
        return out

    @contextmanager
    def run(self):
        with self.env.bind() as guard:
            guard.beat()
            yield Browser(guard, rpc(self.handler))


class BrowserTests(unittest.TestCase):
    def test_fresh_task_jobs_cover_dual_and_single_windows(self):
        for mode, focus in (("timed", ["left", "right", "left"]), ("observe", ["left"]),
                            ("desk", ["left"])):
            bench = Supervisor(mode)
            with bench.run() as task:
                self.assertEqual(set(task.start()), set(focus))
                self.assertFalse(bench.env.site.front)
                for name in focus:
                    self.assertTrue(task.focus(name))
                    self.assertEqual(bench.env.site.front, name)
                self.assertTrue(task.finish())
                self.assertEqual(bench.commands, ["plan", "markers"] +
                                 ["foreground", "release"] * len(focus) + ["drain", "cleared"])
                self.assertTrue(bench.env.jobs.killed)

    def test_shell_alias_or_incomplete_inventory_denies_start(self):
        for key, val in (("flavor", "chromium-headless-shell"), ("version", "unspecified"),
                         ("inventory", None), ("playwright", "unregistered"),
                         ("executable", "28016df6864d302434c9231e1f9f1a8a7ecc512cb2fe3faabb2a36130b96bcf1")):
            bench = Supervisor()
            bench.plan["host"][key] = val
            with bench.run() as task, self.assertRaises(Rejected):
                task.start()
            self.assertFalse(bench.env.jobs.assigned)
        for bad in ("tree", "screen", "mode", "reuse", "count"):
            bench = Supervisor()
            if bad == "tree":
                bench.plan["trees"]["baseline"] = VIEWS["candidate"]
            if bad == "screen":
                bench.plan["display"]["width"] = 1280
            if bad == "mode":
                bench.plan["mode"] = "observe"
            if bad == "reuse":
                bench.plan["windows"][1]["tempRef"] = "tmpleft"
            if bad == "count":
                bench.plan["windows"][1]["kind"] = "count"
            with bench.run() as task, self.assertRaises(Rejected):
                task.start()
            self.assertFalse(bench.env.jobs.assigned)

    def test_no_projection_before_measured_marker(self):
        for fail in ("shared", "late", "task", "language", "headless", "uncontained", "debug",
                     "viewport", "sandboxed", "foreground", "desktop", "other_instance"):
            with self.subTest(fail=fail):
                bench = Supervisor()
                def alter(action, result):
                    if action == "markers":
                        if fail == "shared":
                            result["windows"][0]["pid"] = result["windows"][1]["pid"]
                        if fail == "late":
                            result["pending"] = 1
                        if fail == "uncontained":
                            result["windows"][0]["contained"] = "after_start"
                    if action == "foreground":
                        if fail == "task":
                            result["assignment"] = "other"
                        if fail == "language":
                            result["display"]["locale"] = "en"
                        if fail in ("headless", "sandboxed", "debug"):
                            result["actual"][fail] = fail != "sandboxed"
                        if fail == "viewport":
                            result["display"]["height"] = 890
                        if fail == "foreground":
                            result["foreground"] = "right"
                        if fail == "other_instance":
                            result["instance"]["owner"] = 444
                        if fail == "desktop":
                            result["actual"]["tempRef"] = "other"
                bench.change = alter
                with bench.run() as task, self.assertRaises(Rejected):
                    task.start()
                    task.focus("left")
                self.assertNotIn("release", bench.commands)
                self.assertTrue(bench.env.jobs.killed)

    def test_unknown_late_or_occluded_surface_stops(self):
        for change in ("unregistered", "obscured", "other_desktop"):
            bench = Supervisor()
            def alter(purpose, action, result):
                if purpose == "observer" and action == "read":
                    if change == "unregistered":
                        result["surfaces"].append(dict(marker="extra", owner="job",
                                                       display="foreground", input="routed"))
                    if change == "other_desktop":
                        result["desktop"] = "switched"
                    if change == "obscured":
                        result["surfaces"][0]["display"] = "covered"
            with bench.run() as task:
                task.start()
                task.focus("left")
                bench.env.site.mutate = alter
                with self.assertRaises(Rejected):
                    task.focus("right")
            self.assertEqual(bench.commands.count("release"), 1)
            self.assertTrue(bench.env.jobs.killed)

    def test_retirement_rejects_missing_counts_late_and_hung_context(self):
        for key in ("windows", "processes", "handles", "contexts", "caches", "pending",
                    "late", "temps", "hang"):
            with self.subTest(key=key):
                bench = Supervisor()
                unstick = Event()
                def alter(action, result):
                    if action == "cleared":
                        result[key] = 1 if key != "temps" else []
                    if action == "drain" and key == "hang":
                        unstick.wait(1)
                bench.plan["closeMs"] = 50 if key == "hang" else 500
                bench.change = alter
                try:
                    with bench.run() as task:
                        task.start()
                        task.focus("left")
                        task.focus("right")
                        with self.assertRaises(Rejected):
                            task.finish()
                finally:
                    unstick.set()
                self.assertTrue(bench.env.jobs.killed)
