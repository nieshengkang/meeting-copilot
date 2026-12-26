"""Local confirmed decisions (CCR-029)."""


class Rejected(Exception):
    def __init__(self, reason="ineligible", status=409):
        self.reason = reason
        self.status = status
        super().__init__(status)


def require(condition, reason="ineligible", status=409):
    if not condition:
        raise Rejected(reason, status)
