"""Source loaders: raw downloaded files -> normalised documents (title, text, url, licence).

Downloaded content is treated as untrusted DATA: it is parsed as text, never executed.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import yaml

RAW = Path(__file__).resolve().parents[2] / "data" / "corpus" / "raw"


@dataclass
class Doc:
    doc_id: str
    source: str
    source_type: str
    title: str
    url: str
    licence: str
    text: str
    projects: list[str] = field(default_factory=list)
    injection_test: bool = False


def stable_id(prefix: str, key: str) -> str:
    return f"{prefix}-{hashlib.sha1(key.encode()).hexdigest()[:10]}"


def _front_matter(md: str) -> tuple[dict, str]:
    if md.startswith("---"):
        end = md.find("\n---", 3)
        if end > 0:
            try:
                meta = yaml.safe_load(md[3:end]) or {}
            except yaml.YAMLError:
                meta = {}
            return (meta if isinstance(meta, dict) else {}), md[end + 4:]
    return {}, md


def clean_markdown(md: str) -> str:
    md = re.sub(r"\{\{[<%].*?[>%]\}\}", " ", md, flags=re.S)           # Hugo shortcodes
    md = re.sub(r"\[!INCLUDE[^\]]*\]\([^)]*\)", " ", md)                # Learn includes
    md = re.sub(r":::[^\n]*", " ", md)                                  # Learn ::: blocks
    md = re.sub(r"<!--.*?-->", " ", md, flags=re.S)
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", md)                       # images
    md = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", md)                    # links -> text
    md = re.sub(r"<[^>]+>", " ", md)
    md = re.sub(r"^> \[![A-Z]+\]\s*$", "", md, flags=re.M)              # > [!NOTE]
    md = re.sub(r"[ \t]+", " ", md)
    return re.sub(r"\n{3,}", "\n\n", md).strip()


def _first_heading(body: str) -> str | None:
    m = re.search(r"^#\s+(.+)$", body, flags=re.M)
    return m.group(1).strip() if m else None


def load_k8s(limit: int = 120) -> list[Doc]:
    base = RAW / "k8s" / "content" / "en"
    files = sorted(base.rglob("*.md"))
    # debugging/troubleshooting pages first, then the rest
    files.sort(key=lambda p: (0 if "/debug" in str(p) else 1, str(p)))
    out = []
    for p in files:
        meta, body = _front_matter(p.read_text(errors="replace"))
        text = clean_markdown(body)
        if len(text) < 400:
            continue
        rel = p.relative_to(base).with_suffix("")
        url = "https://kubernetes.io/" + str(rel).replace("_index", "").rstrip("/") + "/"
        out.append(Doc(stable_id("k8s", str(rel)), "k8s", "public", str(meta.get("title") or rel.name), url,
                       "CC BY 4.0", text))
        if len(out) >= limit:
            break
    return out


AZURE_KEYWORDS = re.compile(r"troubleshoot|error|timeout|diagnos|best-practice|faq|throttl|retry|monitor|health|scale|"
                            r"connect|limits|quota|certificate|authenticat|managed-identit|availability|resilien|security")


def load_azure(limit: int = 150) -> list[Doc]:
    base = RAW / "azure" / "articles"
    files = sorted(p for p in base.rglob("*.md") if AZURE_KEYWORDS.search(p.name) and "includes" not in p.parts)
    files.sort(key=lambda p: (0 if re.search(r"troubleshoot|error|timeout|diagnos", p.name) else 1, str(p)))
    out = []
    for p in files:
        meta, body = _front_matter(p.read_text(errors="replace"))
        text = clean_markdown(body)
        if len(text) < 400:
            continue
        rel = p.relative_to(base).with_suffix("")
        out.append(Doc(stable_id("azure", str(rel)), "azure", "public",
                       str(meta.get("title") or _first_heading(body) or rel.name),
                       f"https://learn.microsoft.com/azure/{rel}", "CC BY 4.0", text))
        if len(out) >= limit:
            break
    return out


OWASP_KEYWORDS = re.compile(r"session|cookie|authent|multifactor|password|logging|log|input|injection|error|secret|"
                            r"rest|transport|tls|authoriz|csrf|xss|sql|access|denial|api|credential|oauth|saml|jwt|"
                            r"database|deserial|file|graphql|microservice|kubernetes|docker|mass|query", re.I)


def load_owasp(limit: int = 90) -> list[Doc]:
    files = sorted((RAW / "owasp" / "cheatsheets").glob("*.md"))
    files.sort(key=lambda p: (0 if OWASP_KEYWORDS.search(p.stem) else 1, p.stem))
    out = []
    for p in files:
        body = p.read_text(errors="replace")
        text = clean_markdown(body)
        if len(text) < 400:
            continue
        out.append(Doc(stable_id("owasp", p.stem), "owasp", "public",
                       _first_heading(body) or p.stem.replace("_", " "),
                       f"https://cheatsheetseries.owasp.org/cheatsheets/{p.stem}.html", "CC BY-SA 4.0", text))
        if len(out) >= limit:
            break
    return out


class _PgDocText(HTMLParser):
    """Collect text inside <div id="docContent"> (postgresql.org page body), skipping navigation."""

    VOID = {"br", "img", "hr", "meta", "link", "input", "col", "wbr"}

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.inside = False
        self.skip_at: int | None = None          # depth at which a skipped region (nav/script) started
        self.parts: list[str] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        if not self.inside:
            if tag == "div" and a.get("id") == "docContent":
                self.inside, self.depth = True, 1
            return
        if tag in self.VOID:
            return
        self.depth += 1
        cls = a.get("class") or ""
        if self.skip_at is None and (tag in ("script", "style") or "navheader" in cls or "navfooter" in cls):
            self.skip_at = self.depth
        if tag in ("p", "li", "tr", "h1", "h2", "h3", "pre", "dt", "dd", "div"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if not self.inside or tag in self.VOID:
            return
        if self.skip_at is not None and self.depth == self.skip_at:
            self.skip_at = None
        self.depth -= 1
        if self.depth <= 0:
            self.inside = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self.inside and self.skip_at is None:
            self.parts.append(data)


def load_postgres(limit: int = 80) -> list[Doc]:
    base = RAW / "postgres"
    manifest = json.loads((base / "fetch_manifest.json").read_text())
    out = []
    for page in manifest["pages"]:
        parser = _PgDocText()
        parser.feed((base / page["page"]).read_text(errors="replace"))
        text = re.sub(r"[ \t]+", " ", "".join(parser.parts))
        text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
        if len(text) < 400:
            continue
        title = re.sub(r"\s+", " ", parser.title).replace("PostgreSQL: Documentation: 17:", "").strip()
        out.append(Doc(stable_id("pg", page["page"]), "postgres", "public", title or page["page"], page["url"],
                       "PostgreSQL Licence", text))
        if len(out) >= limit:
            break
    return out
