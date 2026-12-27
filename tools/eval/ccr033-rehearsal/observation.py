"""Read-only organization observer. No image, text, input data or DOM fields."""
from cutover import assess, bounds
from wire import fields, ident, integer, require

_BASE = "receipt agent desktop job frequency sequence source routing coverage surfaces"


class Observer:
    def __init__(self, channel, context):
        self._channel, self._context = channel, context
        self.agent = None
        self._last_front = {}

    def _query(self, action, lease, extra, **params):
        result = self._channel.request("observer", action, **self._context, lease=lease, **params)
        fields(result, _BASE + " " + extra)
        require(result["source"] == "compositor" and result["routing"] == "dispatch" and
                result["coverage"] == "entire_job" and
                integer(result["frequency"]) == lease["frequency"] and
                integer(result["sequence"]) == lease["seq"], "INCOMPLETE")
        require(all(result[k] == self._context[k] for k in ("desktop", "job")), "DENIED")
        agent = ident(result["agent"])
        require(self.agent is None or agent == self.agent, "CONFLICT")
        self.agent = agent
        ident(result["receipt"])
        require(type(result["surfaces"]) is list)
        return result

    def read(self, lease, start, end, foreground, *, ready, shield_ref, system_ref,
             phase, active_ref):
        # No expected foreground is sent. Verify the independently observed
        # marker, occlusion and route, including the *other* registered window.
        result = self._query("read", lease, "sampled expires phase", shield_ref=shield_ref,
                             system_ref=system_ref, phase=phase, active_ref=active_ref)
        require(result["phase"] == phase, "CONFLICT")
        require(start <= integer(result["sampled"]) <= end() <
                integer(result["expires"]) == lease["expires"], "INCOMPLETE")
        expected, seen = set(self._context["windows"]), set()
        for item in result["surfaces"]:
            fields(item, "marker owner display input")
            marker = ident(item["marker"])
            require(marker in expected - seen and item["owner"] == self._context["job"], "DENIED")
            seen.add(marker)
            state = ("foreground", "routed") if marker == foreground else ("covered", "blocked")
            require((item["display"], item["input"]) == state, "DENIED")
        require(not ready or expected == seen, "INCOMPLETE")
        if foreground is not None:
            require(result["sampled"] >= self._last_front.get(foreground, 0), "CONFLICT")
            self._last_front[foreground] = result["sampled"]
        return {"receipt": result["receipt"], "foreground": foreground}

    def audit(self, lease, cuts, counter, kind, active_ref):
        """Report one terminal cut. Keep timing separate from task reclamation."""
        start = integer(counter())
        result = self._query("audit", lease, "heartbeat explicit tree_closed pending sampled",
                             cuts=cuts, kind=kind, active_ref=active_ref)
        sampled = integer(result["sampled"])
        require(start <= sampled <= integer(counter()), "INCOMPLETE")
        beat = bounds(result["heartbeat"])
        require(beat["lower"] <= lease["heartbeat"] <= beat["upper"], "CONFLICT")
        if kind == "explicit":
            require(result["explicit"] is not None and
                    bounds(result["explicit"])["lower"] <= sampled, "INCOMPLETE")
        else:
            require(result["explicit"] is None, "CONFLICT")
        known = set(self._context["windows"])
        seen, displays, inputs, visible = set(), [], [], {}
        unsafe = uncertain = False
        consistent = True
        times = {}
        for item in result["surfaces"]:
            fields(item, "marker last_visible display_off input_off later_display later_input")
            marker = ident(item["marker"])
            require(marker not in seen)
            seen.add(marker)
            last = item["last_visible"]
            visible[marker] = None if last is None else bounds(last)
            if marker in self._last_front:
                consistent &= last is not None and last["lower"] >= self._last_front[marker]
            # A late window is in the evidence even when it never showed data.
            unsafe |= marker not in known and last is not None
            unsafe |= integer(item["later_display"]) + integer(item["later_input"]) > 0
            off, disabled = item["display_off"], item["input_off"]
            for event in (last, off, disabled):
                if event is not None:
                    require(bounds(event)["lower"] <= sampled)
            if marker in self._last_front:
                consistent &= disabled is not None and disabled["lower"] >= self._last_front[marker]
            if last is not None and off is not None:
                unsafe |= last["lower"] > off["upper"]
                uncertain |= last["upper"] > off["lower"]
            times[marker] = {"display": off, "input": disabled}
            displays.append(off)
            inputs.append(disabled)
        for marker in known - seen:
            displays.append(None)
            inputs.append(None)
        report = assess(beat, displays, inputs, frequency=lease["frequency"],
                        explicit=result["explicit"])
        closed = result["tree_closed"]
        if closed is not None:
            require(bounds(closed)["lower"] <= sampled)
            consistent &= closed["lower"] >= max(self._last_front.values(), default=0)
            consistent &= all(v is None or v["upper"] <= closed["lower"]
                              for v in visible.values())
        if unsafe:
            report["timing"] = "FAIL"
        elif (uncertain or not consistent) and report["timing"] == "PASS":
            report["timing"] = "NOT_EXECUTED"
        return dict(**report, receipt=result["receipt"], last_visible=visible, times=times,
                    cause=kind, heartbeat=beat, explicit=result["explicit"],
                    tree_closed=closed, pending=integer(result["pending"]),
                    complete=consistent and known <= seen and None not in displays + inputs)
