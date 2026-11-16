"""Fetch selected PostgreSQL 17 documentation pages (PostgreSQL Licence covers the docs).

    .venv/bin/python scripts/corpus/fetch_postgres_docs.py
Writes data/corpus/raw/postgres/<page>.html and fetch_manifest.json. Polite: 1 request at a time, 0.6 s apart.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "corpus" / "raw" / "postgres"
BASE = "https://www.postgresql.org/docs/17/"
PREFIXES = ("runtime-config", "mvcc", "explicit-locking", "transaction-iso", "monitoring", "errcodes", "indexes",
            "functions-matching", "datatype-datetime", "datetime-", "performance-tips", "using-explain", "routine-vacuum",
            "client-authentication", "auth-", "connect-estab", "kernel-resources", "server-shutdown", "sql-lock",
            "sql-set-transaction", "populate", "wal-", "pgstatstatements", "pgtrgm", "functions-datetime",
            "applevel-consistency", "locking-indexes", "app-pgdump", "backup-dump", "hot-standby", "logical-replication-")
MAX_PAGES = 85


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=30, headers={"User-Agent": "resolveops-capstone-corpus-fetch (educational)"},
                          follow_redirects=True)
    toc = client.get(BASE + "bookindex.html")
    pages = set(re.findall(r'href="([a-z0-9-]+\.html)"', client.get(BASE + "index.html").text))
    for top in sorted(p for p in pages if p.startswith(("runtime-config", "mvcc", "monitoring", "indexes",
                                                        "client-authentication", "performance-tips", "wal"))):
        pages |= set(re.findall(r'href="([a-z0-9-]+\.html)"', client.get(BASE + top).text))
        time.sleep(0.6)
    pages |= set(re.findall(r'href="([a-z0-9-]+\.html)"', toc.text))
    chosen = sorted(p for p in pages if p.startswith(PREFIXES))[:MAX_PAGES]
    manifest = []
    for name in chosen:
        r = client.get(BASE + name)
        if r.status_code == 200:
            (OUT / name).write_text(r.text)
            manifest.append({"page": name, "url": BASE + name, "status": r.status_code, "bytes": len(r.content)})
        time.sleep(0.6)
    (OUT / "fetch_manifest.json").write_text(json.dumps({
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "base": BASE,
        "licence": "PostgreSQL Licence", "pages": manifest}, indent=1))
    print(f"fetched {len(manifest)} pages into {OUT}")


if __name__ == "__main__":
    main()
