"""python -m tadamoo.mods selftest | report FOLDER: what this program runs of the mods."""
from __future__ import annotations

import json
import sys

from tadamoo.mods import compat, selftest


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["selftest"]:
        results = selftest.run()
        for r in results:
            print(("ok   " if r["ok"] else "FAIL ") + r["name"] + ("" if r["ok"] else f"  {r['detail']}"))
        failed = [r for r in results if not r["ok"]]
        print(f"{len(results) - len(failed)} of {len(results)} tried calls work here")
        return 1 if failed else 0
    if args[:1] == ["report"] and len(args) == 2:
        print(json.dumps(compat.scan(args[1]), indent=2, ensure_ascii=False))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
