"""Test-only server and legacy capacity driver for synthetic, temporary v9 stores."""
import secrets
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

e2e = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(e2e))
import j4_server as fixture


def existing(root):
    db = seed(root)
    with db.write_transaction() as c:
        for key in ("a", "x"):
            dataset, epoch = fixture.repo.metadata(c)
            fixture.repo.commit(
                c, operation_id=secrets.token_hex(16), dataset_id=dataset, epoch=epoch,
                action="confirm", target=None,
                labels={"object_label": "退款" if key == "a" else "订单", "metric": "上限" if key == "a" else "超时", "scope": "用户"},
                source={"meeting_id": "mtg_" + key, "utterance_id": "utt_" + key,
                        "start_cp": 0, "end_cp": len(fixture.CASES[key]) - 1},
            )
    return db


seed = fixture.seed
if __name__ == "__main__":
    mode, = sys.argv[1:]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        root = Path(directory).resolve()
        if mode == "managed":
            with patch.object(fixture, "seed", existing):
                fixture.serve(root)
        elif mode in ("legacy", "capacity"):
            with patch("app.domain.decision_memory.service._allowed", return_value=True):
                if mode == "capacity":
                    from j4_capacity import probe
                    probe(root)
                else:
                    fixture.serve(root)
        else:
            raise ValueError("unknown fixture")
