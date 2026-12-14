"""Download an artifact tree into a staging directory.

The downloader is not trusted for integrity: every byte is verified after the
download and before the tree is moved into place. It is trusted only to keep
object names inside the staging directory, which ``_dest`` enforces.

Sources:

* ``file:///abs/path/`` copies a local tree (tests, and mirrors on a mounted
  volume). Symlinks at the source are refused.
* ``gs://bucket/prefix/`` lists and downloads objects through the Cloud
  Storage JSON API with an access token from the GKE metadata server
  (Workload Identity). Standard library only. Tested offline against a local
  fake of the two API calls; not run against Cloud Storage (unverified).
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import urllib.parse
import urllib.request
from pathlib import Path

from .verify import safe_relative

METADATA_TOKEN_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
GCS_API = "https://storage.googleapis.com/storage/v1"
TIMEOUT_S = 60


class FetchError(Exception):
    pass


def _dest(staging: Path, rel: str) -> Path:
    if not safe_relative(rel):
        raise FetchError(f"unsafe object name: {rel!r}")
    target = (staging / rel).resolve()
    if not target.is_relative_to(staging.resolve()):
        raise FetchError(f"object escapes the staging directory: {rel!r}")
    return target


def fetch_tree(source_uri: str, staging: Path, max_total_bytes: int, *, gcs_api: str = GCS_API, token: str | None = None) -> None:
    staging.mkdir(parents=True, exist_ok=False)
    if source_uri.startswith("file://"):
        _fetch_local(Path(urllib.parse.urlparse(source_uri).path), staging, max_total_bytes)
    elif source_uri.startswith("gs://"):
        _fetch_gcs(source_uri, staging, max_total_bytes, gcs_api, token)
    else:
        raise FetchError("source must be file:// or gs://")


def fetch_file(uri: str, target: Path, max_bytes: int, *, gcs_api: str = GCS_API, token: str | None = None) -> None:
    if uri.startswith("file://"):
        src = Path(urllib.parse.urlparse(uri).path)
        st = os.lstat(src)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            raise FetchError("signature source is not a regular file within the size limit")
        shutil.copyfile(src, target)
    elif uri.startswith("gs://"):
        bucket, name = _split_gs(uri)
        _download(gcs_api, bucket, name, target, max_bytes, token or _metadata_token())
    else:
        raise FetchError("signature URI must be file:// or gs://")


def _fetch_local(src: Path, staging: Path, max_total: int) -> None:
    total = 0
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        for name in dirnames + filenames:
            if (Path(dirpath) / name).is_symlink():
                raise FetchError(f"symlink in source: {name}")
        for name in filenames:
            rel = (Path(dirpath) / name).relative_to(src).as_posix()
            target = _dest(staging, rel)
            total += os.lstat(Path(dirpath) / name).st_size
            if total > max_total:
                raise FetchError("source exceeds max_total_bytes")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(dirpath) / name, target, follow_symlinks=False)


def _split_gs(uri: str) -> tuple[str, str]:
    rest = uri[len("gs://") :]
    bucket, _, name = rest.partition("/")
    if not bucket or not name:
        raise FetchError("gs:// URI needs a bucket and an object path")
    return bucket, name


def _metadata_token() -> str:
    req = urllib.request.Request(METADATA_TOKEN_URL, headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - fixed http URL of the metadata server
        return json.load(resp)["access_token"]


def _get(url: str, token: str):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    return urllib.request.urlopen(req, timeout=TIMEOUT_S)  # noqa: S310 - https API URL or a test endpoint


def _download(api: str, bucket: str, name: str, target: Path, max_bytes: int, token: str) -> int:
    url = f"{api}/b/{urllib.parse.quote(bucket, safe='')}/o/{urllib.parse.quote(name, safe='')}?alt=media"
    written = 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with _get(url, token) as resp, open(target, "xb") as out:
        for chunk in iter(lambda: resp.read(1 << 20), b""):
            written += len(chunk)
            if written > max_bytes:
                raise FetchError("object exceeds the size limit")
            out.write(chunk)
    return written


def _fetch_gcs(uri: str, staging: Path, max_total: int, api: str, token: str | None) -> None:
    bucket, prefix = _split_gs(uri)
    if not prefix.endswith("/"):
        prefix += "/"
    token = token or _metadata_token()
    names: list[str] = []
    page = None
    while True:
        query = {"prefix": prefix, "fields": "items(name),nextPageToken"}
        if page:
            query["pageToken"] = page
        with _get(f"{api}/b/{urllib.parse.quote(bucket, safe='')}/o?{urllib.parse.urlencode(query)}", token) as resp:
            listing = json.load(resp)
        names += [item["name"] for item in listing.get("items", [])]
        page = listing.get("nextPageToken")
        if not page:
            break
    if not names:
        raise FetchError("no objects under the source prefix")
    total = 0
    for name in sorted(names):
        rel = name[len(prefix) :]
        if rel.endswith("/"):  # folder placeholder objects
            continue
        target = _dest(staging, rel)
        total += _download(api, bucket, name, target, max_total - total, token)
