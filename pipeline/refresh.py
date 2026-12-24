"""Monthly refresh: extract the latest releases, build, evaluate, and swap only if the evals pass."""
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from evals import accuracy, intents
from evals import site as site_eval
from pipeline import extract

DATA = Path("data")


def releases():
    u = "https://overturemaps-us-west-2.s3.amazonaws.com/?list-type=2&prefix=release/&delimiter=/"
    return sorted(set(re.findall(r"release/(\d{4}-\d\d-\d\d\.\d+)/", urllib.request.urlopen(u, timeout=60).read().decode())))


def main():
    have = {re.search(r"\d{4}-\d\d-\d\d\.\d+", p.name).group() for p in (DATA / "raw").glob("places-VN-*.parquet")}
    old, new = sorted(set(releases()) | have)[-2:]
    print(f"{old} -> {new}")
    for rel, what in ((old, "places"), (new, "places"), (new, "areas")):
        if not (DATA / f"raw/{what}-VN-{rel}.parquet").exists():
            extract.run(rel, "VN", what, DATA / "raw")
    nxt = DATA / "next"
    nxt.mkdir(exist_ok=True)
    # Each step runs in its own process so its memory is returned before the next one starts.
    subprocess.run([sys.executable, "-m", "pipeline.build", "--new", new, "--old", old, "--out", str(nxt / "places.db")], check=True)
    subprocess.run([sys.executable, "-m", "pipeline.site", "--release", new, "--out", str(nxt / "site")], check=True)
    from app.engine import Engine
    e = Engine(nxt / "places.db")
    share = sum(not intents.check(e, c)[0] for c in intents.CASES) / len(intents.CASES)
    print(f"intents {share:.1%}")
    if share < 0.9 or not accuracy.main(str(nxt / "places.db")) or not site_eval.main(str(nxt / "places.db"), str(nxt / "site")):
        sys.exit("Evals failed. The live dataset was not touched; inspect data/next/.")
    prev = DATA / "previous"
    prev.mkdir(exist_ok=True)
    for f in ("places.points.npy", "places.db", "site.elev.npy", "site.cover.npy", "site.db"):
        if (DATA / f).exists():
            shutil.move(DATA / f, prev / f)
        shutil.move(nxt / f, DATA / f)
    print("Swapped in. Restart the API to serve it.")


if __name__ == "__main__":
    main()
