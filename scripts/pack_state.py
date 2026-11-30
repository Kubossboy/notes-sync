"""Gzip var/atlas.sqlite3 -> var/atlas.sqlite3.gz for the state branch. Exits non-zero (loudly) if too big."""
import gzip, shutil, sqlite3, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.database.retention import STATE_LIMIT_BYTES  # noqa: E402


def pack(src="var/atlas.sqlite3", dst="var/atlas.sqlite3.gz", limit=STATE_LIMIT_BYTES) -> int:
    con = sqlite3.connect(src)
    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    if ok != "ok":
        raise SystemExit(f"state DB integrity check failed: {ok}")
    with open(src, "rb") as f, gzip.open(dst, "wb", compresslevel=6) as g:
        shutil.copyfileobj(f, g)
    raw, gz = Path(src).stat().st_size, Path(dst).stat().st_size
    print(f"state DB {raw/1e6:.1f} MB -> gzip {gz/1e6:.1f} MB (limit {limit/1e6:.0f} MB)")
    if gz > limit:
        raise SystemExit(f"ERROR: compressed state {gz} bytes exceeds {limit}; prune more before committing")
    return gz


if __name__ == "__main__":
    pack()
