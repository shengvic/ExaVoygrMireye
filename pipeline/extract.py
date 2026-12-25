"""Extract one country's places and admin divisions from an Overture Maps release (public S3 bucket).

Usage: python -m pipeline.extract --release 2026-12-16.0 [--country VN] [--what places|divisions]
"""
import argparse
import os
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as fs
import pyarrow.parquet as pq

BUCKET = "overturemaps-us-west-2/release"
# Rough boxes only prune row groups; the exact cut is made on the country code.
BBOX = {"VN": (102.0, 8.0, 110.0, 23.6)}
PLACE_COLS = ["id", "confidence", "websites", "emails", "socials", "phones", "brand", "addresses",
              "names", "sources", "operating_status", "basic_category", "taxonomy", "bbox"]


def s3():
    opts = {"anonymous": True, "region": "us-west-2"}
    if os.environ.get("HTTPS_PROXY"):
        opts["proxy_options"] = os.environ["HTTPS_PROXY"]
    if os.environ.get("SSL_CERT_FILE"):
        opts["tls_ca_file_path"] = os.environ["SSL_CERT_FILE"]
    return fs.S3FileSystem(**opts)


def bbox_filter(box):
    x0, y0, x1, y1 = box
    f = pc.field
    # Anything that overlaps the box, including shapes that start outside it.
    return ((f("bbox", "xmin") <= x1) & (f("bbox", "xmax") >= x0)
            & (f("bbox", "ymin") <= y1) & (f("bbox", "ymax") >= y0))


def run(release, country, what, out: Path):
    path = {"places": "theme=places/type=place", "divisions": "theme=divisions/type=division",
            "areas": "theme=divisions/type=division_area"}[what]
    dset = ds.dataset(f"{BUCKET}/{release}/{path}/", filesystem=s3(), format="parquet")
    cols = PLACE_COLS if what == "places" else None
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{what}-{country}-{release}.parquet"
    tmp = dest.with_suffix(".tmp")
    writer, n, t = None, 0, time.time()
    for b in dset.to_batches(columns=cols, filter=bbox_filter(BBOX[country])):
        if not b.num_rows:
            continue
        if what == "places":
            keep = [bool(a) and a[0].get("country") == country for a in b.column("addresses").to_pylist()]
        else:
            keep = [c == country for c in b.column("country").to_pylist()]
        b = b.filter(pa.array(keep))
        if not b.num_rows:
            continue
        writer = writer or pq.ParquetWriter(tmp, b.schema, compression="zstd")
        writer.write_batch(b)
        n += b.num_rows
    if not writer:
        raise SystemExit(f"no {what} rows for {country} in {release}")
    writer.close()
    tmp.replace(dest)
    print(f"{dest.name}: {n:,} rows, {dest.stat().st_size/1e6:.0f} MB, {time.time()-t:.0f}s")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--release", required=True)
    p.add_argument("--country", default="VN", choices=BBOX)
    p.add_argument("--what", default="places", choices=["places", "divisions", "areas"])
    p.add_argument("--out", type=Path, default=Path("data/raw"))
    a = p.parse_args()
    run(a.release, a.country, a.what, a.out)
