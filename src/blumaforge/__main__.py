import sys


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--self-test":
        from .selftest import run as self_test
        return self_test(argv[1] if len(argv) > 1 else None)
    from .app import run
    return run([sys.argv[0], *argv])


if __name__ == "__main__":
    raise SystemExit(main())
