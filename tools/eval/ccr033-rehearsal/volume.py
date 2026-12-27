"""Handle-relative NTFS I/O for a pre-provisioned private W volume.

No ACL mutation, host discovery, path parameters or administrative fallback.
Only the non-interactive custodian owns the private work directory. The
launcher independently prevents other code from running as that custodian.
"""
from contextlib import ExitStack, contextmanager
import ctypes as c
from dataclasses import dataclass
import re
import struct

from win_api import BOOL, DWORD, HANDLE, P, PWSTR, Native, owned
from win_peer import _no_thread_token, _sid
from wire import BUSINESS, fields, require


U64, U16 = c.c_uint64, c.c_uint16
_STATUS = c.c_int32
_DIR, _FILE = 0x1200a3, 0x130083
_GUID = r"\\\\\?\\Volume\{[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}\}\\"


class Unicode(c.Structure):
    _fields_ = [("length", U16), ("maximum", U16), ("buffer", PWSTR)]


class Attr(c.Structure):
    _fields_ = [("size", DWORD), ("root", HANDLE), ("name", P(Unicode)),
                ("flags", DWORD), ("security", HANDLE), ("qos", HANDLE)]


class Io(c.Structure):
    _fields_ = [("status", HANDLE), ("info", U64)]


class Standard(c.Structure):
    _fields_ = [("allocation", U64), ("size", U64), ("links", DWORD),
                ("deleted", c.c_byte), ("directory", c.c_byte)]


class FileId(c.Structure):
    _fields_ = [("serial", U64), ("identity", c.c_ubyte * 16)]


class Basic(c.Structure):
    _fields_ = [("created", U64), ("access", U64), ("written", U64), ("change", U64),
                ("flags", DWORD)]


class Disk(Native):
    def __init__(self):
        super().__init__()
        require([c.sizeof(t) for t in (Unicode, Attr, Io, Standard, FileId, Basic)]
                == [16, 48, 16, 24, 24, 40])
        declarations = {
            "kernel32": {
                "GetDriveTypeW": (DWORD, PWSTR),
                "GetVolumeInformationByHandleW": (BOOL, HANDLE, PWSTR, DWORD, P(DWORD),
                                                  P(DWORD), P(DWORD), PWSTR, DWORD),
                "GetFileInformationByHandleEx": (BOOL, HANDLE, DWORD, HANDLE, DWORD),
                "GetFinalPathNameByHandleW": (DWORD, HANDLE, PWSTR, DWORD, DWORD),
                "SetFilePointerEx": (BOOL, HANDLE, c.c_int64, HANDLE, DWORD),
                "FlushFileBuffers": (BOOL, HANDLE),
                "GetCurrentProcess": (HANDLE,),
            },
            "advapi32": {
                "GetSecurityInfo": (DWORD, HANDLE, DWORD, DWORD, P(HANDLE), P(HANDLE),
                                    P(HANDLE), P(HANDLE), P(HANDLE)),
                "GetSecurityDescriptorControl": (BOOL, HANDLE, P(U16), P(DWORD)),
                "GetAclInformation": (BOOL, HANDLE, HANDLE, DWORD, DWORD),
                "GetAce": (BOOL, HANDLE, DWORD, P(HANDLE)),
                "DuplicateToken": (BOOL, HANDLE, DWORD, P(HANDLE)),
                "AccessCheck": (BOOL, HANDLE, HANDLE, DWORD, HANDLE, HANDLE,
                                P(DWORD), P(DWORD), P(BOOL)),
            },
            "ntdll": {
                "NtCreateFile": (_STATUS, P(HANDLE), DWORD, P(Attr), P(Io), HANDLE,
                                 DWORD, DWORD, DWORD, DWORD, HANDLE, DWORD),
                "NtSetInformationFile": (_STATUS, HANDLE, P(Io), HANDLE, DWORD, DWORD),
            },
        }
        for name, specs in declarations.items():
            dll = c.WinDLL(name + ".dll", winmode=0x800, use_last_error=True)
            for method, (result, *args) in specs.items():
                fn = getattr(dll, method)
                fn.argtypes, fn.restype = args, result
                setattr(self, method, fn)


def _string(api, sid):
    value = HANDLE()
    require(sid and api.ConvertSidToStringSidW(sid, c.byref(value)), "DENIED")
    with owned(api, value.value, release="LocalFree"):
        return c.wstring_at(value.value)


def _security(api, handle, owner, directory):
    """Strict owner-only allow ACEs plus actual effective token access."""
    sid, acl, sd = HANDLE(), HANDLE(), HANDLE()
    require(api.GetSecurityInfo(handle, 1, 7, c.byref(sid), None, c.byref(acl),
                                None, c.byref(sd)) == 0, "DENIED")
    with owned(api, sd.value, release="LocalFree"):
        require(acl.value and _string(api, sid.value) == owner, "DENIED")
        control, version = U16(), DWORD()
        require(api.GetSecurityDescriptorControl(sd.value, c.byref(control), c.byref(version))
                and control.value & 0x100c == (0x1004 if directory else 4), "DENIED")
        # Root is protected. Object-inherit + inherit-only grants only the
        # private worker access to newly created objects. No role/group grants.
        expected = [(0, _DIR), (9, _FILE)] if directory else [(16, _FILE)]
        size = (DWORD * 3)()
        require(api.GetAclInformation(acl.value, size, c.sizeof(size), 2)
                and size[0] == len(expected), "DENIED")
        for i, (flags, mask) in enumerate(expected):
            ptr = HANDLE()
            require(api.GetAce(acl.value, i, c.byref(ptr)) and ptr.value, "DENIED")
            kind, mode, length, access = struct.unpack("<BBHI", c.string_at(ptr.value, 8))
            require(length >= 16 and (kind, mode, access) == (0, flags, mask)
                    and _string(api, ptr.value + 8) == owner, "DENIED")
        _no_thread_token(api)
        primary, copy = HANDLE(), HANDLE()
        require(api.OpenProcessToken(api.GetCurrentProcess(), 10, c.byref(primary)), "DENIED")
        with ExitStack() as handles:
            handles.enter_context(owned(api, primary.value))
            require(_sid(api, primary.value) == owner and
                    api.DuplicateToken(primary.value, 1, c.byref(copy)), "DENIED")
            handles.enter_context(owned(api, copy.value))
            mapping = (DWORD * 4)(0x120089, 0x120116, 0x1200a0, 0x1f01ff)
            privileges = c.create_string_buffer(1024)
            length, granted, allowed = DWORD(len(privileges)), DWORD(), BOOL()
            require(api.AccessCheck(sd.value, copy.value, 0x02000000, mapping, privileges,
                                    c.byref(length), c.byref(granted), c.byref(allowed))
                    and allowed.value, "DENIED")
            rights = _DIR if directory else _FILE
            # Owner may have implicit WRITE_DAC. No additional data rights.
            require(granted.value & ~0x40000 == rights, "DENIED")


def _get(api, h, kind, ty):
    item = ty()
    require(api.GetFileInformationByHandleEx(h, kind, c.byref(item), c.sizeof(item)), "DENIED")
    return item


@dataclass(frozen=True)
class Stamp:
    identity: str
    length: int
    created: int
    written: int
    changed: int
    flags: int


class Volume:
    def __init__(self, policy):
        fields(policy, "root volume directory owner isolation")
        require(re.fullmatch(_GUID + r"[a-zA-Z0-9_-]{1,64}", policy["root"])
                and re.fullmatch("[0-9a-f]{16}", policy["volume"])
                and re.fullmatch("[0-9a-f]{32}", policy["directory"])
                and re.fullmatch("S-1-5-21(?:-[0-9]{1,10}){4}", policy["owner"])
                and policy["isolation"] == "local_private_unsynced", "DENIED")
        self.api, self.policy = Disk(), policy.copy()

    def inspect(self, handle, leaf=None):
        api, cfg = self.api, self.policy
        directory = leaf is None
        expected = cfg["root"] + ("" if directory else "\\" + leaf)
        full, fs, flags = c.create_unicode_buffer(512), c.create_unicode_buffer(32), DWORD()
        require(api.GetFinalPathNameByHandleW(handle, full, len(full), 1) == len(expected)
                and full.value == expected, "DENIED")
        require(api.GetVolumeInformationByHandleW(handle, None, 0, None, None,
                                                  c.byref(flags), fs, len(fs))
                and fs.value == "NTFS" and flags.value & 0x40008 == 0x40008, "DENIED")
        info = _get(api, handle, 18, FileId)
        name = bytes(info.identity).hex()
        require(f"{info.serial:016x}" == cfg["volume"] and name != "0"*32
                and (name == cfg["directory"]) == directory, "DENIED")
        std = _get(api, handle, 1, Standard)
        basic = _get(api, handle, 0, Basic)
        require(not std.deleted and std.links == 1 and std.directory == int(directory)
                and std.size <= BUSINESS and basic.flags in
                ((0x10, 0x30) if directory else (0x20, 0x80)), "DENIED")
        streams = c.create_string_buffer(1024)
        if api.GetFileInformationByHandleEx(handle, 7, streams, len(streams)):
            nxt, size, length = struct.unpack_from("<IIQ", streams)
            require(not directory and nxt == 0 and length == std.size and size == 14
                    and streams.raw[24:38] == "::$DATA".encode("utf-16-le"), "DENIED")
        else:
            require(directory and api.error() == 38, "DENIED")  # No directory data stream.
        _security(api, handle, cfg["owner"], directory)
        return Stamp(name, std.size, basic.created, basic.written, basic.change, basic.flags)

    @contextmanager
    def directory(self):
        api, root = self.api, self.policy["root"]
        require(api.GetDriveTypeW(root[:root.rindex("\\") + 1]) == 3, "DENIED")
        # BACKUP_SEMANTICS | OPEN_REPARSE_POINT. No share-write or share-delete.
        h = api.CreateFileW(root, _DIR, 1, None, 3, 0x02200000, None)
        with owned(api, h):
            before = self.inspect(h)
            yield h
            after = self.inspect(h)
            require((after.identity, after.created) == (before.identity, before.created),
                    "CONFLICT")

    @contextmanager
    def file(self, root, leaf, *, new=False, metadata=False):
        require(re.fullmatch(r"[a-f0-9]{32}\.(tmp|obj)", leaf))
        buf = c.create_unicode_buffer(leaf)
        name = Unicode(2 * len(leaf), 2 * len(buf), c.cast(buf, PWSTR))
        attr = Attr(c.sizeof(Attr), root, c.pointer(name), 0x1000, None, None)  # DONT_REPARSE
        io, out = Io(), HANDLE()
        rights = _FILE if new else (0x120080 if metadata else 0x120081)
        # Exclusive, synchronous, non-directory and open any reparse point itself.
        status = self.api.NtCreateFile(c.byref(out), rights, c.byref(attr), c.byref(io),
                                       None, 0, 0, 2 if new else 1,
                                       0x200060 | (2 if new else 0), None, 0)
        require(status == 0, "CONFLICT")
        with owned(self.api, out.value):
            require(io.info == (2 if new else 1), "CONFLICT")
            yield out.value

    def rename(self, root, h, target):
        require(re.fullmatch(r"[a-f0-9]{32}\.obj", target))
        tail = target.encode("utf-16-le")
        # FILE_RENAME_INFORMATION, ReplaceIfExists=FALSE, same pinned root.
        raw = struct.pack("<QQI", 0, root, len(tail)) + tail
        data, result = c.create_string_buffer(raw), Io()
        require(self.api.NtSetInformationFile(h, c.byref(result), data, len(raw), 10) == 0,
                "CONFLICT")

    def listing(self, root):
        """Directory names only. Never follow unknown entries or open their data."""
        names, restart = set(), True
        while True:
            page = c.create_string_buffer(65536)
            if not self.api.GetFileInformationByHandleEx(root, 11 if restart else 10, page, len(page)):
                require(self.api.error() == 18, "INCOMPLETE")
                return names
            restart = False
            offset = 0
            while True:
                # FILE_ID_BOTH_DIR_INFO.FileName starts at byte 104.
                require(offset + 104 <= len(page))
                nxt = struct.unpack_from("<I", page, offset)[0]
                size = struct.unpack_from("<I", page, offset + 60)[0]
                require(0 < size <= 510 and size % 2 == 0 and offset+104+size <= len(page))
                leaf = page.raw[offset+104:offset+104+size].decode("utf-16-le")
                if leaf not in (".", ".."):
                    require(leaf not in names and re.fullmatch(r"[a-f0-9]{32}\.(tmp|obj)", leaf),
                            "CONFLICT")
                    names.add(leaf)
                if not nxt:
                    break
                require(nxt >= 104+size and nxt % 8 == 0)
                offset += nxt
