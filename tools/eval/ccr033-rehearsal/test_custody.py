import test_inventory

import ctypes as c
import struct
import unittest
from copy import deepcopy
from threading import Event, Thread
from unittest.mock import patch

import volume
from journal import Journal
from test_peer import Replay, registration
from test_witness import session
from wire import Rejected, encode, require, sha
from witness import Witness


_POLICY = dict(root=r"\\?\Volume{00000000-0000-0000-0000-000000000001}\private_1",
               volume="0000000100000002", directory=(1).to_bytes(16, "little").hex(),
               owner="S-1-5-21-111-222-333-444", isolation="local_private_unsynced")


class Files(Replay):
    """Win32/NT object replay. No disk access, token queries or device configuration."""
    def __init__(self):
        super().__init__(registration())
        self.files, self.objects, self.policy = {}, [], _POLICY.copy()
        self.security = {}
        self.streams = False
        self.drive, self.fs, self.redirect = 3, "NTFS", False
        self.extra_rights = self.bad_inheritance = False
        self.access = self.acl = True
        self.directory = self.create("", True)
        self.calls = []

    def create(self, name, directory=False):
        obj = dict(name=name, directory=directory, data=b"", links=1,
                   owner=self.policy["owner"], flags=16 if directory else 32,
                   serial=int(self.policy["volume"], 16), number=len(self.objects)+1,
                   created=133_000_000_000_000_000)
        self.objects.append(obj)
        if not directory:
            self.files[name] = obj
        return obj

    def GetDriveTypeW(self, name):
        assert name == self.policy["root"].rsplit("\\", 1)[0] + "\\"
        return self.drive

    def CreateFileW(self, name, rights, share, security, disposition, flags, template):
        assert name == self.policy["root"] and (share, disposition, flags) == (1, 3, 0x02200000)
        return self.new(self.directory)

    def GetFinalPathNameByHandleW(self, handle, buf, size, mode):
        leaf = self.owned[handle]["name"]
        buf.value = self.policy["root"] + ("\\" + leaf if leaf else "")
        if self.redirect:
            buf.value += ".redirected"
        return len(buf.value)

    def GetVolumeInformationByHandleW(self, h, v, size, serial, length, flags, fs, n):
        fs.value = self.fs
        flags._obj.value = 0x40008
        return True

    def GetFileInformationByHandleEx(self, handle, kind, ptr, n):
        obj = self.owned[handle]
        if kind in (10, 11):
            if kind == 11:
                self.entries = list(self.files)
            if not self.entries:
                self.err = 18
                return False
            name = self.entries.pop().encode("utf-16-le")
            struct.pack_into("<I", ptr, 60, len(name))
            ptr[104:104+len(name)] = name
        elif kind == 18:
            ptr._obj.serial = obj["serial"]
            ptr._obj.identity[:] = obj["number"].to_bytes(16, "little")
        elif kind == 0:
            ptr._obj.created, ptr._obj.flags = obj["created"], obj["flags"]
        elif kind == 1:
            ptr._obj.links, ptr._obj.directory = obj["links"], obj["directory"]
            ptr._obj.size = len(obj["data"])
        elif kind == 7:
            if obj["directory"]:
                self.err = 38
                return False
            struct.pack_into("<IIQ", ptr, 0, 32 if self.streams else 0, 14, len(obj["data"]))
            ptr[24:38] = "::$DATA".encode("utf-16-le")
        else:
            raise AssertionError
        return True

    def GetSecurityInfo(self, handle, kind, flags, owner, group, dacl, sacl, out):
        obj = self.owned[handle]
        owner._obj.value = 22
        self.sid_ref[22] = obj["owner"]
        descriptor = self.new(obj)
        dacl._obj.value = out._obj.value = descriptor
        return 0

    def GetSecurityDescriptorControl(self, sd, control, version):
        control._obj.value = (0x1004 if self.owned[sd]["directory"] else 4)
        return True

    def GetAclInformation(self, acl, size, n, kind):
        size[0] = (2 if self.owned[acl]["directory"] else 1) + int(not self.acl)
        return True

    def GetAce(self, acl, i, ptr):
        flags, mask = ((0, 0x1200a3), (9, 0x130083))[i] if self.owned[acl]["directory"] else (
            0 if self.bad_inheritance else 16, 0x130083)
        self.ace = c.create_string_buffer(struct.pack("<BBHI", 0, flags, 24, mask))
        ptr._obj.value = c.addressof(self.ace)
        self.sid_ref[ptr._obj.value + 8] = self.policy["owner"]
        return True

    def GetCurrentProcess(self):
        return 1

    def OpenProcessToken(self, process, rights, token):
        token._obj.value = self.new(type(self.worker.token)(self.policy["owner"], "", 1, 2, 0))
        return True

    def DuplicateToken(self, h, level, t):
        t._obj.value = self.new("copy")
        return True

    def AccessCheck(self, sd, token, desired, mapping, privileges, size, granted, allowed):
        assert desired == 0x02000000 and self.owned[token] == "copy"
        rights = 0x1200a3 if self.owned[sd]["directory"] else 0x130083
        granted._obj.value = rights | (0x80000 if self.extra_rights else 0)
        allowed._obj.value = self.access
        return True

    def NtCreateFile(self, out, rights, attr, io, _, attributes, share, disp, options, *rest):
        assert self.owned[attr._obj.root] is self.directory
        assert share == 0 and options & 0x200000 and attr._obj.flags == 0x1000
        name = attr._obj.name.contents.buffer
        self.calls.append(("open", name, rights))
        if disp == 2:
            if name in self.files:
                return -1
            self.create(name)
        if name not in self.files or any(self.files[name] is obj for obj in self.owned.values()):
            return -1
        out._obj.value = self.new(self.files[name])
        io._obj.info = disp
        return 0

    def NtSetInformationFile(self, handle, result, data, n, kind):
        replace, root, size = struct.unpack_from("<QQI", data)
        assert not replace and self.owned[root] is self.directory and kind == 10
        name = data.raw[20:20+size].decode("utf-16-le")
        if name in self.files:
            return -1
        obj = self.owned[handle]
        self.files[name] = self.files.pop(obj["name"])
        obj["name"] = name
        self.calls.append(("rename", name))
        return 0

    def FlushFileBuffers(self, handle):
        self.calls.append(("flush", self.owned[handle]["name"]))
        return True

    def SetFilePointerEx(self, h, pos, offset, base):
        return pos == base == 0

    def WriteFile(self, handle, buf, length, written, ref):
        obj = self.owned[handle]
        obj["data"] = c.string_at(buf, length)
        self.calls.append(("write", obj["name"]))
        written._obj.value = length
        return True

    def ReadFile(self, handle, buf, length, count, ref):
        obj = self.owned[handle]
        count._obj.value = min(len(obj["data"]), length)
        self.calls.append(("read", obj["name"]))
        c.memmove(buf, obj["data"], count._obj.value)
        return True


class Register:
    """Independent management ledger for the synthetic W1 provider."""
    def __init__(self, link):
        self.link, self.other = link, link.handler
        self.files, self.disposed = Files(), {}
        self.page_size = 64

    def rows(self):
        serial, rows = 0, {}
        for op, record in self.link.calls:
            if op == "reserve":
                serial += 1
                if record.get("purpose") == "custody":
                    row = record.copy()
                    del row["purpose"]
                    done = self.disposed.get(row["object_ref"])
                    rows[row["object_ref"]] = dict(**row, reservation=f"held_{serial}",
                                                   binding=None, disposal=done,
                                                   status="disposed" if done else "held")
                elif record.get("purpose") == "custody_binding":
                    row = rows[record["object_ref"]]
                    require(row["reservation"] == record["parent"] and row["binding"] is None)
                    row["binding"] = record["binding"]
        return list(rows.values())

    def __call__(self, op, **params):
        purpose = params.get("purpose")
        if op in ("current", "inventory") and purpose == "custody_policy":
            return dict(policy=_POLICY.copy(), domain=self.link.domain)
        if op in ("current", "inventory") and purpose == "custody_inventory":
            rows, offset, digest = self.rows(), params["offset"], "0" * 64
            for row in rows:
                digest = sha(encode(dict(prior=digest, row=row)))
            end = offset + self.page_size
            return dict(rows=rows[offset:end], domain=self.link.domain,
                        offset=offset, manifest=digest, more=end < len(rows))
        if op == "current" and purpose == "custody_publication":
            for action, req in self.link.calls:
                if action == "recognize" and req["reservation"] == params["reservation"]:
                    return dict(reservation=req["reservation"], custody=req["custody"],
                                receipt="ok_" + req["reservation"])
            return {}
        if self.other is not None:
            return self.other(op, **params)
        return {}


def store(w):
    link = w._transport
    if not hasattr(link, "custody"):
        link.custody = Register(link)
        link.handler = link.custody
    with patch.object(volume, "Disk", return_value=link.custody.files):
        return Journal.recover(w) if w.closed else Journal(w)


def stage(j, data=b"Synthetic"):
    return j.stage(data, kind="S", category="sealed")


def recognize(w, *refs):
    held = w.call("reserve", category="action", kind="S")
    receipt = w.call("recognize", **held, ticket_ref="T",
                     custody=sha(encode(dict(refs=list(refs)))))
    return held | receipt


def cold(link):
    link.mutate = None
    link.stop()
    return store(Witness.recover(link, anchor=deepcopy(link.state), counter=link.counter))


class CustodyTests(unittest.TestCase):
    def fresh(self):
        self.w, self.link = session()
        self.j = store(self.w)
        self.api = self.link.custody.files

    def test_native_layout_and_managed_root(self):
        self.assertEqual([c.sizeof(t) for t in (volume.Unicode, volume.Attr, volume.Io,
                         volume.Standard, volume.FileId, volume.Basic)], [16, 48, 16, 24, 24, 40])
        for patch_value in (dict(root=r"\\office\share"), dict(root=r"C:\Users"),
                            dict(root=_POLICY["root"] + r"\..\outside"),
                            dict(isolation="sync"), dict(owner="Everyone")):
            with patch.object(volume, "Disk") as ctor, self.assertRaises(Rejected):
                volume.Volume(_POLICY | patch_value)
            ctor.assert_not_called()

    def test_root_and_object_drift(self):
        for owner, name, value in (
            ("api", "drive", 4), ("api", "fs", "exFAT"), ("api", "redirect", True),
            ("api", "streams", True), ("api", "access", False), ("api", "extra_rights", True),
            ("api", "bad_inheritance", True), ("api", "acl", False),
            ("directory", "serial", 1), ("directory", "owner", "S-1-1-0"),
            ("directory", "flags", 0x410), ("directory", "number", 91),
            ("file", "flags", 0x400), ("file", "links", 2), ("file", "number", 123),
            ("file", "serial", 1), ("file", "owner", "S-1-1-0"),
            ("file", "data", b"syntHetic"), ("file", "flags", 0x1000),
        ):
            with self.subTest(owner=owner, field=name, value=value):
                self.fresh()
                ref = stage(self.j)
                if owner == "api":
                    setattr(self.api, name, value)
                else:
                    obj = self.api.directory if owner == "directory" else self.api.files[ref+".obj"]
                    obj[name] = value
                with self.assertRaises(Rejected):
                    self.j.audit(ref)
                self.assertFalse(self.api.owned)
                self.assertTrue(self.w.closed)

    def test_recheck_on_same_open_handle(self):
        self.fresh()
        ref = stage(self.j)
        original = self.api.ReadFile
        def change(handle, *args):
            result = original(handle, *args)
            if self.api.owned[handle]["name"] == ref+".obj":
                self.api.owned[handle]["links"] = 2
            return result
        self.api.ReadFile = change
        with self.assertRaises(Rejected):
            self.j.audit(ref)
        self.assertFalse(self.api.owned)

    def test_private_copy_exclusive_rename_and_pending_boundary(self):
        self.fresh()
        old = bytearray(b"source")
        ref = stage(self.j, bytes(old))
        old[:] = b"tamper"
        rows = self.j.metadata()
        self.assertEqual([r["category"] for r in rows], ["sealed", "pending"])
        self.assertEqual([entry[0] for entry in self.api.calls if entry[0] not in ("read", "open")],
                         ["write", "flush", "rename", "flush"] * 2)
        self.assertEqual(self.j.audit(ref), b"source")
        with self.assertRaises(Rejected):
            self.j.read(ref)
        self.j.publish((ref,), **recognize(self.w, ref))
        self.assertEqual(self.j.read(ref), b"source")
        with self.assertRaises(Rejected):
            self.j.audit(ref)
        with patch("journal.token_hex", return_value=ref), self.assertRaises(Rejected):
            stage(self.j, b"again")
        self.assertEqual(self.api.files[ref+".obj"]["data"], b"source")
        self.assertFalse(self.api.owned)

    def test_single_writer_and_no_release_before_flush(self):
        self.fresh()
        entered, release, result = Event(), Event(), []
        original = self.api.FlushFileBuffers
        def paused(handle):
            entered.set()
            if not release.wait(3):
                return False
            return original(handle)
        self.api.FlushFileBuffers = paused
        worker = Thread(target=lambda: result.append(stage(self.j)))
        worker.start()
        try:
            self.assertTrue(entered.wait(3))
            held = self.link.custody.rows()
            self.assertEqual(len(held), 1)
            with self.assertRaises(Rejected):
                stage(self.j)
            with self.assertRaises(Rejected):
                self.j.read(held[0]["object_ref"])
        finally:
            release.set()
            worker.join(5)
        self.assertEqual(result, [held[0]["object_ref"]])
        self.assertFalse(self.api.owned)

    def test_receipt_bound_to_ordered_unique_objects(self):
        for change in ("mismatch", "order", "duplicate", "fabricated"):
            with self.subTest(change=change):
                self.fresh()
                refs = (stage(self.j), stage(self.j, b"part"))
                receipt = recognize(self.w, *refs)
                swapped = refs[::-1] if change == "order" else refs
                if change == "duplicate":
                    swapped = refs + refs
                if change == "mismatch":
                    receipt["receipt"] = "unknown"
                if change == "fabricated":
                    receipt["reservation"] = "other"
                with self.assertRaises(Rejected):
                    self.j.publish(swapped, **receipt)
                with self.assertRaises(Rejected):
                    self.j.read(refs[0])

    def test_crash_points_are_cleanup_only(self):
        for cut, physical in (("before", []), ("reservation", ["missing"]),
                              ("create", ["temp"]), ("flush", ["temp"]), ("rename", ["final"]),
                              ("descriptor", ["final", "temp"]),
                              ("pre_recognition", ["final"] * 2),
                              ("lost_reply", ["final"] * 2), ("published", ["final"] * 2)):
            with self.subTest(cut=cut):
                self.fresh()
                if cut in ("reservation", "lost_reply"):
                    def disconnect(op, reply):
                        if op == ("reserve" if cut == "reservation" else "recognize"):
                            raise OSError
                    self.link.mutate = disconnect
                elif cut == "create":
                    self.api.WriteFile = lambda *args: False
                elif cut in ("flush", "rename", "descriptor"):
                    stop_at = {"flush": 1, "rename": 2, "descriptor": 3}[cut]
                    original = self.api.FlushFileBuffers
                    def flush(handle):
                        original(handle)
                        return sum(t[0] == "flush" for t in self.api.calls) != stop_at
                    self.api.FlushFileBuffers = flush
                if cut in ("reservation", "create", "flush", "rename", "descriptor"):
                    with self.assertRaises(Rejected):
                        stage(self.j)
                elif cut != "before":
                    ref = stage(self.j)
                    if cut == "lost_reply":
                        with self.assertRaises(Rejected):
                            recognize(self.w, ref)
                    elif cut == "published":
                        self.j.publish((ref,), **recognize(self.w, ref))
                self.assertFalse(self.api.owned)
                self.api.calls.clear()
                self.link.custody.page_size = 1
                restored = cold(self.link)
                rows = restored.metadata()
                self.assertEqual([r["physical"] for r in rows], physical)
                for fn in (restored.audit, restored.read):
                    with self.assertRaises(Rejected):
                        fn("a"*32)
                with self.assertRaises(Rejected):
                    stage(restored)
                self.assertTrue(all(op == ("open", op[1], 0x120080) for op in self.api.calls))
                self.assertFalse(self.api.owned)

    def test_cold_replacement_same_length_and_permissions(self):
        for field in ("number", "created"):
            for index in (0, 1):
                with self.subTest(field=field, row=index):
                    self.fresh()
                    stage(self.j)
                    row = self.link.custody.rows()[index]
                    obj = self.api.files[row["object_ref"] + ".obj"]
                    self.assertEqual(row["binding"], dict(
                        volume=f"{obj['serial']:016x}",
                        identity=obj["number"].to_bytes(16, "little").hex(),
                        created=f"{obj['created']:016x}"))
                    obj[field] += 19
                    self.api.calls.clear()
                    with self.assertRaises(Rejected):
                        cold(self.link).metadata()
                    self.assertTrue(all(op[0] == "open" and op[2] == 0x120080
                                        for op in self.api.calls))
                    self.assertFalse(self.api.owned)

    def test_early_crash_quarantines_unbound_name_before_first_write(self):
        self.fresh()
        original = self.api.GetFileInformationByHandleEx
        def crash(handle, *args):
            if self.api.owned[handle]["name"].endswith(".tmp"):
                raise OSError
            return original(handle, *args)
        self.api.GetFileInformationByHandleEx = crash
        with self.assertRaises(Rejected):
            stage(self.j)
        self.api.GetFileInformationByHandleEx = original
        self.assertFalse(any(op[0] == "write" for op in self.api.calls))
        self.api.calls.clear()
        restored = cold(self.link)
        row, = restored.metadata()
        self.assertEqual((row["binding"], row["physical"], row["status"]),
                         (None, "unknown", "held"))
        self.assertFalse(self.api.calls)
        self.link.custody.disposed[row["object_ref"]] = "spurious"
        with self.assertRaises(Rejected):
            restored.metadata()

    def test_lost_binding_reply_is_known_temp_without_write(self):
        self.fresh()
        def disconnect(op, reply):
            if op == "reserve" and self.link.calls[-1][1].get("purpose") == "custody_binding":
                raise OSError
        self.link.mutate = disconnect
        with self.assertRaises(Rejected):
            stage(self.j)
        row, = cold(self.link).metadata()
        self.assertIsNotNone(row["binding"])
        self.assertEqual(row["physical"], "temp")
        self.assertFalse(any(op[0] in ("write", "read") for op in self.api.calls))

    def test_128_bit_replay_ids_above_255(self):
        self.fresh()
        self.api.objects.extend([None] * 253)
        stage(self.j)
        rows = cold(self.link).metadata()
        self.assertEqual([row["binding"]["identity"] for row in rows],
                         [i.to_bytes(16, "little").hex() for i in (255, 256)])
        self.assertEqual([row["physical"] for row in rows], ["final", "final"])

    def test_unregistered_and_false_disposal(self):
        for mode in ("foreign", "false", "absent", "done"):
            with self.subTest(mode=mode):
                self.fresh()
                ref = stage(self.j)
                restored = cold(self.link)
                if mode == "foreign":
                    self.api.create("f"*32 + ".tmp")
                if mode in ("false", "done"):
                    self.link.custody.disposed[ref] = "disposed1"
                if mode in ("absent", "done"):
                    self.api.files.pop(ref+".obj")
                if mode in ("foreign", "false"):
                    with self.assertRaises(Rejected):
                        restored.metadata()
                else:
                    row = restored.metadata()[0]
                    self.assertEqual(row["physical"], "missing")
                    self.assertEqual(row["status"], "disposed" if mode == "done" else "held")
                self.assertFalse(self.api.owned)
