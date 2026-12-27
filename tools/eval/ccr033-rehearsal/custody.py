"""Physical custody of private copies. No rendering or stage permissions here."""
import ctypes as c
from dataclasses import dataclass

from volume import Stamp
from win_api import DWORD
from wire import require, sha


@dataclass(frozen=True)
class Sealed:
    ref: str
    stamp: Stamp
    digest: str


class Custody:
    def __init__(self, volume):
        self.volume = volume

    def _bytes(self, h, size):
        api = self.volume.api
        buf, count = c.create_string_buffer(size), DWORD()
        require(api.SetFilePointerEx(h, 0, None, 0)
                and api.ReadFile(h, buf, size, c.byref(count), None)
                and count.value == size, "INCOMPLETE")
        return buf.raw

    def _binding(self, stamp):
        # Volume.inspect has verified the volume serial on this very handle.
        require(stamp.created > 0, "DENIED")
        return dict(volume=self.volume.policy["volume"], identity=stamp.identity,
                    created=f"{stamp.created:016x}")

    def seal(self, root, ref, data, check, bind):
        """Source is a by-value copy from the private pipe, never a caller handle."""
        vol, count = self.volume, DWORD()
        tmp, final = ref + ".tmp", ref + ".obj"
        with vol.file(root, tmp, new=True) as h:
            empty = vol.inspect(h, tmp)
            require(empty.length == 0)
            binding = self._binding(empty)
            bind(binding)  # Register the open object before writing a single byte.
            check()
            require(vol.inspect(h, tmp) == empty, "CONFLICT")
            require(vol.api.WriteFile(h, c.c_char_p(data), len(data), c.byref(count), None)
                    and count.value == len(data) and vol.api.FlushFileBuffers(h), "INCOMPLETE")
            stamp = vol.inspect(h, tmp)
            require(self._binding(stamp) == binding and stamp.length == len(data)
                    and self._bytes(h, stamp.length) == data and vol.inspect(h, tmp) == stamp,
                    "CONFLICT")
            check()
            vol.rename(root, h, final)
            require(vol.api.FlushFileBuffers(h), "INCOMPLETE")
            renamed = vol.inspect(h, final)
            require(self._binding(renamed) == binding and renamed.length == stamp.length,
                    "CONFLICT")
        # Last-write time can settle only when the last write handle closes.
        with vol.file(root, final) as h:
            stable = vol.inspect(h, final)
            require(stable.identity == renamed.identity and stable.length == renamed.length
                    and stable.created == renamed.created and self._bytes(h, stable.length) == data
                    and vol.inspect(h, final) == stable, "CONFLICT")
        return Sealed(ref, stable, sha(data))

    def read(self, root, sealed):
        vol, final = self.volume, sealed.ref + ".obj"
        with vol.file(root, final) as h:
            require(vol.inspect(h, final) == sealed.stamp, "CONFLICT")
            data = self._bytes(h, sealed.stamp.length)
            require(sha(data) == sealed.digest and vol.inspect(h, final) == sealed.stamp, "CONFLICT")
            return data

    def survey(self, rows):
        """Reconcile every name, including failed-create and pre-rename cases."""
        vol = self.volume
        with vol.directory() as root:
            names = vol.listing(root)
            remaining = names.copy()
            for row in rows:
                ref = row["object_ref"]
                matches = names & {ref + ".tmp", ref + ".obj"}
                require(len(matches) <= 1, "CONFLICT")
                physical = "missing"
                if matches:
                    leaf = matches.pop()
                    remaining.remove(leaf)
                    if row["binding"] is None:
                        # Crash between create and bind: quarantine even an empty
                        # file. A name alone grants no right to open or remove it.
                        physical = "unknown"
                    else:
                        physical = "temp" if leaf.endswith(".tmp") else "final"
                        with vol.file(root, leaf, metadata=True) as handle:
                            stamp = vol.inspect(handle, leaf)
                            require(self._binding(stamp) == row["binding"], "CONFLICT")
                            if physical == "final":
                                require(stamp.length == row["length"], "CONFLICT")
                            require(vol.inspect(handle, leaf) == stamp, "CONFLICT")
                require(physical == "missing" or row["status"] != "disposed", "CONFLICT")
                row["physical"] = physical
            require(not remaining and vol.listing(root) == names, "CONFLICT")
