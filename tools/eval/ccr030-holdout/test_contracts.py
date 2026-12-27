import json
import os
import tempfile
import subprocess
import sys
import unittest
from pathlib import Path

from contracts import MAX_BYTES, ContractError, decode, packet, sha256, split_rows, strict_loads


def sample(n=1, **opts):
    return packet("S", [dict(id=f"s{i}", payload={}) for i in range(n)],
                  batch="b", run="r", **opts)


class FormatTests(unittest.TestCase):
    def test_opaque_failures(self):
        for bad in (b'\xff', b'\xef\xbb\xbf{}', r'{"k":1,"\u006b":1}', '"\\ud800"',
                    '1.5', 'Infinity', 'NaN', 'false true', str(2**53), '['*17 + ']'*17):
            with self.subTest(bad=bad), self.assertRaisesRegex(ContractError, "^INVALID$"):
                strict_loads(bad)
        self.assertEqual(strict_loads("["*16 + "]"*16), json.loads("["*16 + "]"*16))

    def test_inclusive_limits(self):
        a = b'"' + b'x' * (MAX_BYTES-2) + b'"'
        self.assertEqual(len(strict_loads(a)), MAX_BYTES-2)
        with self.assertRaises(ContractError):
            strict_loads(a+b" ")
        self.assertEqual(len(strict_loads(sample(10000))["records"]), 10000)
        with self.assertRaises(ContractError):
            sample(10001)

    def test_wire(self):
        def read(data):
            return decode(data, batch="b", run="r", kind="S", parents=[])
        original = read(sample())
        for changes in (dict(mode=True), dict(count=True), dict(count=2), dict(lane="holdout"),
                        dict(schema="ccr030/1"), dict(batch="z"), dict(run="x"), dict(revision=0),
                        dict(kind="A"), dict(revision=2), dict(records=original["records"]*2, count=2),
                        dict(parents=[dict(id="p",sha256="a"*64)])):
            with self.assertRaises(ContractError):
                read(json.dumps({**original, **changes}))

    def test_splits(self):
        parts=[sample(),sample().replace(b's0',b't0')]
        index=[dict(count=1,offset=i,sha256=sha256(b)) for i,b in enumerate(parts)]
        self.assertEqual(len(split_rows(parts,index)),2)
        for items in (parts[:1],parts[::-1],[parts[0]]*2, [parts[0],parts[1]+b' ']):
            with self.assertRaises(ContractError):
                split_rows(items,index)

    def test_cli_denies_external_grants(self):
        for args in (["observe", "abc"], ["--real", "secretText"], ["preflight","../secretText"]):
            p=subprocess.run([sys.executable,"-B",str(Path(__file__).with_name("cli.py")),*args],
                             capture_output=True)
            self.assertNotEqual(p.returncode,0)
            self.assertEqual(p.stderr,b"")
            self.assertEqual(json.loads(p.stdout),dict(status="REJECTED",code="DENIED"))

    def test_old_and_new_lanes_cannot_authorize_each_other(self):
        script=Path(__file__).resolve().with_name("cli.py")
        env=dict(os.environ, CCR031_REAL="true", CCR031_ROLE="D")
        result=subprocess.run([sys.executable,"-B",str(script),"preflight"],env=env,capture_output=True)
        self.assertFalse(json.loads(result.stdout)["real_authorized"])
        with tempfile.TemporaryDirectory() as root:
            plan=Path(root)/"synthetic.json"
            plan.write_bytes(sample())
            old=script.parent.parent/"ccr030"/"split.py"
            rejected=subprocess.run([sys.executable,"-B",str(old),str(plan)],capture_output=True)
            self.assertEqual(rejected.returncode,2)
            self.assertIn(b"Synthetic evaluation rejected",rejected.stderr)
