"""Local entry point. No command can select an app profile, file or account."""
import json
import sys

from contracts import ContractError, check


def dispatch(args):
    # The managed registration area and real identities are NOT provisioned.
    # A synthetic rehearsal uses only built-in, generated materials.
    check(args in (["preflight"], ["rehearse"]), "DENIED")
    if args == ["preflight"]:
        return dict(status="OK", lane="synthetic", real_authorized=False,
                    release=False, resume_writes=False)
    from test_flow import rehearse
    return rehearse()


def main():
    try:
        reply=dispatch(sys.argv[1:])
        text=json.dumps(reply,ensure_ascii=True,allow_nan=False)
    except Exception as exc:
        print(json.dumps(dict(status="REJECTED",
                              code=exc.code if isinstance(exc,ContractError) else "INCOMPLETE")))
        return 2
    print(text)
    return 0 if reply.get("status")=="OK" else 1


if __name__ == "__main__":
    sys.exit(main())
