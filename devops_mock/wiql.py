"""A small WIQL (Work Item Query Language) subset -> parameterised Postgres SQL.

Supported (enough for ResolveOps and the portal):
    SELECT [f1], [f2] FROM WorkItems
    WHERE <cond> AND <cond> ...
    ORDER BY [f] [ASC|DESC], ...
    cond := [Field] (= | <> | > | < | >= | <=) value
          | [Field] [NOT] IN (value, ...)
          | [Field] UNDER 'Area\\Path'
          | [Field] [NOT] CONTAINS 'text'        (Tags, Title)
    value := 'string' | number | @Today [+|- n] | @project | @Me
Not supported (returns a clear 400): OR, parentheses grouping, EVER, link queries.

Date semantics mirror ADO: without timePrecision=true, date fields compare by calendar day (UTC here).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

DATE_FIELDS = {
    "System.CreatedDate", "System.ChangedDate", "Microsoft.VSTS.Common.ResolvedDate",
    "Microsoft.VSTS.Common.ClosedDate", "Microsoft.VSTS.Common.StateChangeDate",
    "Microsoft.VSTS.Common.ActivatedDate",
}
INT_FIELDS = {"System.Id", "System.Rev", "Microsoft.VSTS.Common.Priority"}
IDENTITY_FIELDS = {"System.AssignedTo", "System.CreatedBy", "System.ChangedBy",
                   "Microsoft.VSTS.Common.ResolvedBy", "Microsoft.VSTS.Common.ClosedBy",
                   "Microsoft.VSTS.Common.ActivatedBy"}
_FIELD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.]*$")
_TOKEN = re.compile(r"""
    \s*(
      \[[^\]]+\]                      # [Field.Name]
    | '(?:[^']|'')*'                  # 'string' ('' escapes ')
    | @[A-Za-z]+(?:\s*[-+]\s*\d+)?    # @Today - 7
    | >=|<=|<>|=|>|<|\(|\)|,
    | -?\d+(?:\.\d+)?
    | [A-Za-z_]+
    )""", re.X)


class WiqlError(ValueError):
    """Raised for syntax we do not support; the API maps it to HTTP 400 like ADO does."""


@dataclass
class WiqlQuery:
    columns: list[str]
    where_sql: str
    params: list
    order_by: list[tuple[str, str]] = field(default_factory=list)


def _tokens(text: str) -> list[str]:
    pos, out = 0, []
    text = text.strip().rstrip(";")
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise WiqlError(f"Unexpected WIQL text near: {text[pos:pos + 25]!r}")
        out.append(m.group(1))
        pos = m.end()
    return out


def _field(tok: str) -> str:
    if not (tok.startswith("[") and tok.endswith("]")):
        raise WiqlError(f"Expected [Field] but got {tok!r}")
    name = tok[1:-1].strip()
    if not _FIELD_RE.match(name):
        raise WiqlError(f"Invalid field name {name!r}")
    return name


class _Parser:
    def __init__(self, text: str, project: str, me: str | None, today: date | None,
                 time_precision: bool) -> None:
        self.t = _tokens(text)
        self.i = 0
        self.project, self.me = project, me
        self.today = today or datetime.now(timezone.utc).date()
        self.time_precision = time_precision
        self.params: list = []

    # -- token helpers
    def peek(self, k: int = 0) -> str | None:
        return self.t[self.i + k] if self.i + k < len(self.t) else None

    def take(self, expected: str | None = None) -> str:
        tok = self.peek()
        if tok is None:
            raise WiqlError("Unexpected end of WIQL")
        if expected and tok.upper() != expected:
            raise WiqlError(f"Expected {expected} but got {tok!r}")
        self.i += 1
        return tok

    def kw(self, word: str) -> bool:
        tok = self.peek()
        return tok is not None and tok.upper() == word

    # -- grammar
    def parse(self) -> WiqlQuery:
        self.take("SELECT")
        cols = [_field(self.take())]
        while self.kw(","):
            self.take()
            cols.append(_field(self.take()))
        self.take("FROM")
        src = self.take()
        if src.upper() != "WORKITEMS":
            raise WiqlError("Only FROM WorkItems is supported (no link queries)")
        where = ["true"]
        if self.kw("WHERE"):
            self.take()
            where = [self.cond()]
            while self.kw("AND"):
                self.take()
                where.append(self.cond())
            if self.kw("OR"):
                raise WiqlError("OR is not supported by the mock; use IN (...) instead")
        order: list[tuple[str, str]] = []
        if self.kw("ORDER"):
            self.take()
            self.take("BY")
            while True:
                f = _field(self.take())
                direction = "ASC"
                if self.kw("ASC") or self.kw("DESC"):
                    direction = self.take().upper()
                order.append((f, direction))
                if not self.kw(","):
                    break
                self.take()
        if self.peek() is not None:
            raise WiqlError(f"Unexpected token {self.peek()!r}")
        return WiqlQuery(cols, " and ".join(where), self.params, order)

    def value(self):
        tok = self.take()
        if tok.startswith("'"):
            return tok[1:-1].replace("''", "'")
        if tok.startswith("@"):
            name = re.match(r"@([A-Za-z]+)", tok).group(1).lower()
            offset = re.search(r"([-+])\s*(\d+)", tok)
            if name == "today":
                d = self.today
                if offset:
                    n = int(offset.group(2))
                    d = d + timedelta(days=n if offset.group(1) == "+" else -n)
                return d.isoformat()
            if name == "project":
                return self.project
            if name == "me":
                if not self.me:
                    raise WiqlError("@Me needs an authenticated identity")
                return self.me
            raise WiqlError(f"Unsupported macro {tok}")
        if re.fullmatch(r"-?\d+(?:\.\d+)?", tok):
            return float(tok) if "." in tok else int(tok)
        if tok == "(":
            raise WiqlError("Parenthesised groups are not supported by the mock")
        raise WiqlError(f"Expected a value but got {tok!r}")

    def lhs(self, f: str) -> str:
        """SQL expression for a field (field name always passed as a bind parameter)."""
        if f == "System.Id":
            return "id"
        self.params.append(f)
        if f in INT_FIELDS:
            return "(fields->>%s)::int"
        if f in DATE_FIELDS:
            return "(fields->>%s)::timestamptz" if self.time_precision else "((fields->>%s)::timestamptz at time zone 'UTC')::date"
        return "(fields->>%s)"

    def literal(self, f: str, v) -> str:
        if f in DATE_FIELDS:
            self.params.append(str(v))
            return "%s::timestamptz" if self.time_precision else "(%s::timestamptz at time zone 'UTC')::date"
        if f in INT_FIELDS:
            self.params.append(int(v))
            return "%s"
        self.params.append(str(v))
        return "%s"

    def cond(self) -> str:
        f = _field(self.take())
        negate = False
        if self.kw("NOT"):
            self.take()
            negate = True
        op = self.take().upper()

        if f in IDENTITY_FIELDS and op in ("=", "<>", "IN"):
            vals = self._in_values() if op == "IN" else [self.value()]
            parts = []
            for v in vals:
                self.params.extend([f, str(v), f, str(v)])
                parts.append("(fields->%s->>'uniqueName' = %s or fields->%s->>'displayName' = %s)")
            expr = "(" + " or ".join(parts) + ")"
            return f"not coalesce({expr}, false)" if (op == "<>" or negate) else expr

        if op in ("=", "<>", ">", "<", ">=", "<="):
            v = self.value()
            left = self.lhs(f)
            return f"{left} {op} {self.literal(f, v)}"
        if op == "IN":
            vals = self._in_values()
            left = self.lhs(f)
            items = ", ".join(self.literal(f, v) for v in vals)
            return f"{'not ' if negate else ''}coalesce({left} in ({items}), false)"
        if op == "UNDER":
            v = str(self.value())
            self.params.extend([f, v, f, v.rstrip("\\") + "\\%"])
            # escape '' : area paths contain backslashes, which are LIKE's default escape char
            return "((fields->>%s) = %s or (fields->>%s) like %s escape '')"
        if op == "CONTAINS":
            v = str(self.value())
            self.params.extend([f, f"%{v}%"])
            expr = "coalesce((fields->>%s) ilike %s, false)"
            return f"not {expr}" if negate else expr
        raise WiqlError(f"Unsupported operator {op}")

    def _in_values(self) -> list:
        self.take("(")
        vals = [self.value()]
        while self.kw(","):
            self.take()
            vals.append(self.value())
        self.take(")")
        return vals


def parse_wiql(text: str, *, project: str, me: str | None = None, today: date | None = None,
               time_precision: bool = False) -> WiqlQuery:
    return _Parser(text, project, me, today, time_precision).parse()


def order_sql(order: list[tuple[str, str]]) -> tuple[str, list]:
    if not order:
        return "order by id", []
    parts, params = [], []
    for f, d in order:
        if f == "System.Id":
            parts.append(f"id {d}")
        elif f in INT_FIELDS:
            parts.append(f"(fields->>%s)::int {d} nulls last")
            params.append(f)
        elif f in DATE_FIELDS:
            parts.append(f"(fields->>%s)::timestamptz {d} nulls last")
            params.append(f)
        else:
            parts.append(f"(fields->>%s) {d} nulls last")
            params.append(f)
    return "order by " + ", ".join(parts) + ", id", params
