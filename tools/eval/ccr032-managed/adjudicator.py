"""A19 isolated judge. The private pipe is never inherited by either browser."""
from multiprocessing import get_context
from threading import Lock

from rubrics import Book
from wire import BUSINESS, ROWS, Rejected, fields, frame, ident, integer, require, unframe


def _read(pipe):
    return unframe(pipe.recv_bytes(BUSINESS + 4), business=True)


def _judge(book, pipe):
    """Only the trusted parent can open a session or collect the locked submissions."""
    notes, seen = [], set()
    current, slot, seq, done = None, 0, 0, False
    try:
        while True:
            msg = _read(pipe)
            op = msg.get("op")
            if op == "seal":
                fields(msg, "op")
                pipe.send_bytes(frame(dict(notes=notes), business=True))
                return
            if op == "bind":
                fields(msg, "op slot session")
                require(integer(msg["slot"], 1) == slot + 1 <= 80)
                current = ident(msg["session"])
                require(current not in seen)
                seen.add(current)
                slot, seq, done = slot+1, 0, False
                response = {"bound": True}
            else:
                fields(msg, "op session seq answer")
                require(op == "answer" and current is not None and not done)
                require(msg["session"] == current and integer(msg["seq"], 1) == seq + 1)
                require(len(notes) < ROWS, "INCOMPLETE")
                result = book.check(slot, msg["answer"])
                seq, done = seq + 1, result
                notes.append(dict(slot=slot, session=current, seq=seq,
                                  answer=msg["answer"], correct=result))
                response = {"accepted": result}
            pipe.send_bytes(frame(response))
    except Exception:
        try:
            pipe.send_bytes(frame(dict(rejected=True)))
        except Exception:
            pass
    finally:
        pipe.close()


class Judge:
    """Single-use and terminal on protocol errors, loss of authority or worker death."""
    def __init__(self, book, guard):
        require(type(book) is Book and callable(guard), "DENIED")
        self.guard = guard
        ctx = get_context("spawn")
        self._pipe, self._child = ctx.Pipe()
        self._proc = ctx.Process(target=_judge, args=(book, self._child), daemon=True)
        self._lock, self._retired = Lock(), False

    def __enter__(self):
        require(self.guard() is True and not self._retired and self._proc.pid is None, "DENIED")
        self._proc.start()
        self._child.close()
        return self

    def __exit__(self, *_):
        self._retired = True
        self._pipe.close()
        if self._proc.pid is not None:
            self._proc.join(2)
            if self._proc.is_alive():
                self._proc.terminate()
                self._proc.join(2)
            require(not self._proc.is_alive(), "INCOMPLETE")

    def _rpc(self, command, field):
        require(self._lock.acquire(False), "CONFLICT")
        try:
            require(not self._retired and self.guard() is True, "DENIED")
            self._pipe.send_bytes(frame(command, business=True))
            require(self._pipe.poll(10), "INCOMPLETE")
            response = fields(_read(self._pipe), [field])
            require(self.guard() is True, "DENIED")
            if command["op"] == "seal":
                self._retired = True
            return response[field]
        except Exception:
            self._retired = True
            raise Rejected("DENIED") from None
        finally:
            self._lock.release()

    def bind(self, session, slot):
        require(self._rpc(dict(op="bind", session=session, slot=slot), "bound") is True, "DENIED")

    def submit(self, session, seq, answer):
        result = self._rpc(dict(op="answer", session=session, seq=seq, answer=answer), "accepted")
        require(type(result) is bool)
        return result

    def seal(self):
        return self._rpc(dict(op="seal"), "notes")
