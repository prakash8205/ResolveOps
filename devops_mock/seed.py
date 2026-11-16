"""Deterministic, re-runnable seed for the mock Azure DevOps service.

    .venv/bin/python -m devops_mock.seed            # wipes ado_mock.* and regenerates everything

Produces (same output on every run - fixed RNG seed and fixed time window):
  * 2 projects, 25 identities, PATs (hashes of values in .env), service-hook subscriptions
  * ~150 Bugs with full revision history (created -> triaged -> active -> resolved -> QA -> closed,
    plus QA failures, reopenings, escalations, blocked items, duplicates) between
    2026-10-05 09:00 IST and 2026-11-13 18:00 IST
  * comments, attachment metadata, synthetic application logs (data/mock_logs/)
  * data/seed/ground_truth.jsonl - hidden truth per bug (category, root cause, fix, duplicate_of ...)
    used to build the gold evaluation set. NOT served by the mock API.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from devops_mock import seed_catalog as C
from devops_mock import store
from devops_mock.db import apply_schema, get_pool
from devops_mock.settings import ROOT, get_mock_settings
from devops_mock.store import Identity

SEED = 20261116
START = datetime(2026, 10, 5, 3, 30, tzinfo=timezone.utc)      # Mon 05-Oct-2026 09:00 IST
END = datetime(2026, 11, 13, 12, 30, tzinfo=timezone.utc)      # Fri 13-Nov-2026 18:00 IST (anchor "now")
N_BUGS = 150
IST = timedelta(hours=5, minutes=30)
LOG_DIR = ROOT / "data" / "mock_logs"
TRUTH = ROOT / "data" / "seed" / "ground_truth.jsonl"

# hours ranges per severity for each lifecycle step
DUR = {
    "triage": {1: (0.2, 1), 2: (1, 8), 3: (4, 30), 4: (8, 72)},
    "activate": {1: (0.1, 1), 2: (1, 24), 3: (4, 72), 4: (12, 120)},
    "resolve": {1: (2, 14), 2: (8, 72), 3: (24, 140), 4: (48, 260)},
    "to_qa": {1: (1, 6), 2: (2, 24), 3: (4, 48), 4: (8, 72)},
    "verify": {1: (2, 10), 2: (4, 36), 3: (8, 60), 4: (12, 96)},
    "close": {1: (4, 24), 2: (12, 72), 3: (24, 120), 4: (24, 160)},
}
SEV_LABEL = {1: "1 - Critical", 2: "2 - High", 3: "3 - Medium", 4: "4 - Low"}
IMPACT = {1: "High - outage or revenue loss, no workaround", 2: "Significant - major function degraded",
          3: "Moderate - workaround exists", 4: "Low - cosmetic or minor"}


def ident_id(user: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{C.ORG}/{user}"))


class Seeder:
    def __init__(self, *, log_dir: Path = LOG_DIR, truth_path: Path = TRUTH) -> None:
        self.log_dir, self.truth_path = Path(log_dir), Path(truth_path)
        self.rng = random.Random(SEED)
        self.s = get_mock_settings()
        self.schema = self.s.schema_name
        self.people = {u: Identity(ident_id(u), name, f"{u}@{C.DOMAIN}") for name, u, _t, _r in C.PEOPLE}
        self.by_team: dict[str, list[str]] = defaultdict(list)
        self.by_role: dict[str, list[str]] = defaultdict(list)
        for _name, u, team, role in C.PEOPLE:
            self.by_team[team].append(u)
            self.by_role[role].append(u)
        self.truth: list[dict] = []
        self.open_by_arch: dict[str, list[int]] = defaultdict(list)

    # ------------------------------------------------------------------ helpers
    def who(self, user: str) -> Identity:
        return self.people[user]

    def pick(self, seq):
        return self.rng.choice(seq)

    def hours(self, step: str, sev: int) -> timedelta:
        lo, hi = DUR[step][sev]
        return timedelta(hours=self.rng.uniform(lo, hi))

    def dev_for(self, area: str) -> str:
        return self.pick(self.by_team[C.AREAS[area]])

    def qa_for(self, project: str) -> str:
        return self.pick(self.by_team["QA-Alpha" if project == "Alpha" else "QA-Beta"] + self.by_team["QA-Shared"])

    @staticmethod
    def release_for(project: str, when: datetime, offset: int = 0) -> str:
        rels = C.RELEASES[project]
        idx = max(i for i, (_v, d) in enumerate(rels) if datetime.fromisoformat(d).date() <= when.date()) \
            if any(datetime.fromisoformat(d).date() <= when.date() for _v, d in rels) else 0
        return rels[min(idx + offset, len(rels) - 1)][0]

    @staticmethod
    def sprint_for(project: str, when: datetime) -> str:
        name = C.SPRINTS[0][0]
        for n, d in C.SPRINTS:
            if datetime.fromisoformat(d).date() <= when.date():
                name = n
        return f"{project}\\{name}"

    def creation_times(self, n: int) -> list[datetime]:
        days, weights = [], []
        d = START
        release_days = [datetime.fromisoformat(x).date() for p in C.RELEASES.values() for _v, x in p]
        while d.date() <= END.date():
            if d.weekday() < 5:
                days.append(d)
                after_release = any(0 <= (d.date() - r).days <= 3 for r in release_days)
                weights.append(2.2 if after_release else 1.0)
            d += timedelta(days=1)
        times = []
        for _ in range(n):
            day = self.rng.choices(days, weights)[0]
            local_minutes = self.rng.randint(9 * 60, 20 * 60)              # 09:00-20:00 IST
            t = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - IST + timedelta(minutes=local_minutes)
            times.append(min(t, END - timedelta(minutes=30)))
        return sorted(times)

    @staticmethod
    def fill(text: str, vars_: dict) -> str:
        """Replace only known {name} placeholders (signatures may contain literal JSON braces)."""
        return re.sub(r"\{(\w+)\}", lambda m: str(vars_.get(m.group(1), m.group(0))), text)

    def make_vars(self, project: str, when: datetime) -> dict:
        r = self.rng
        return {"region": self.pick(C.REGIONS), "release": self.release_for(project, when),
                "card": self.pick(C.CARDS), "pct": r.randint(5, 40), "currency": self.pick(C.CURRENCIES),
                "n": r.randint(3, 40), "n2": r.randint(41, 99), "country": self.pick(C.COUNTRIES),
                "language": self.pick(C.LANGS), "locale": self.pick(C.LOCALES), "idp": self.pick(C.IDPS),
                "appver": f"7.{r.randint(2, 6)}.{r.randint(0, 3)}"}

    # ------------------------------------------------------------------ main
    def run(self) -> dict:
        load_dotenv(ROOT / ".env")
        apply_schema(self.s.database_url)
        pool = get_pool(self.s.database_url)
        with pool.connection() as conn:
            self.reset(conn)
            self.seed_reference(conn)
            plan = [a for a in C.ARCHETYPES for _ in range(3)]
            weights = [{1: 1.0, 2: 2.0, 3: 2.0, 4: 1.3}[a["severity"]] for a in C.ARCHETYPES]
            while len(plan) < N_BUGS - len(C.INJECTION_TICKETS):
                plan.append(self.rng.choices(C.ARCHETYPES, weights)[0])
            self.rng.shuffle(plan)
            plan += [dict(inj, key="injection", titles=[inj["title"]], repro=None, signature="", vars=[])
                     for inj in C.INJECTION_TICKETS]
            times = self.creation_times(len(plan))
            # injection tickets get late creation slots (recent, still open) - swap them to the end
            for k in range(len(C.INJECTION_TICKETS)):
                times[-(k + 1)], times[-(k + 4)] = times[-(k + 4)], times[-(k + 1)]
            times[-len(C.INJECTION_TICKETS):] = sorted(times[-len(C.INJECTION_TICKETS):])
            for arch, created in zip(plan, times):
                self.seed_bug(conn, arch, created)
            conn.execute(f"select setval('{self.schema}.work_item_id_seq', "
                         f"(select max(id) from {self.schema}.work_items) + 1, false)")
            self.seed_hooks(conn)
            conn.commit()
            stats = self.stats(conn)
        self.truth_path.parent.mkdir(parents=True, exist_ok=True)
        with self.truth_path.open("w") as f:
            for t in sorted(self.truth, key=lambda x: x["id"]):
                f.write(json.dumps(t) + "\n")
        return stats

    def reset(self, conn) -> None:
        conn.execute(f"truncate {self.schema}.hook_deliveries, {self.schema}.hook_subscriptions, "
                     f"{self.schema}.comments, {self.schema}.work_item_updates, {self.schema}.work_items, "
                     f"{self.schema}.pats, {self.schema}.identities, {self.schema}.projects restart identity cascade")
        conn.execute(f"alter sequence {self.schema}.work_item_id_seq restart with 1001")
        if self.log_dir.exists():
            for p in self.log_dir.rglob("*.log"):
                p.unlink()

    def seed_reference(self, conn) -> None:
        for name, desc in C.PROJECTS.items():
            conn.execute(f"insert into {self.schema}.projects values (%s,%s,%s)",
                         (str(uuid.uuid5(uuid.NAMESPACE_URL, f"{C.ORG}/project/{name}")), name, desc))
        for name, u, team, role in C.PEOPLE:
            conn.execute(f"insert into {self.schema}.identities values (%s,%s,%s,%s,%s)",
                         (ident_id(u), name, f"{u}@{C.DOMAIN}", team, role))
        pats = [("DEVOPS_MOCK_PORTAL_PAT", "portal", "portal.admin", ["vso.work", "vso.work_write"]),
                ("ADO_PAT", "resolveops", "resolveops-bot", ["vso.work", "vso.work_write"]),
                ("DEVOPS_MOCK_READONLY_PAT", "readonly", "resolveops-bot", ["vso.work"])]
        for env_key, label, user, scopes in pats:
            value = os.getenv(env_key)
            if not value:
                raise SystemExit(f"{env_key} missing in .env - run scripts/setup/init_local_secrets.py")
            conn.execute(f"insert into {self.schema}.pats values (%s,%s,%s,%s)",
                         (hashlib.sha256(value.encode()).hexdigest(), label, ident_id(user), scopes))

    def seed_hooks(self, conn) -> None:
        pw = os.getenv("DEVOPS_MOCK_HOOK_PASSWORD")
        if not pw:
            return
        for ev in ("workitem.created", "workitem.updated"):
            store.create_subscription(conn, self.schema, ev, self.s.hook_url, self.s.hook_user, pw)

    # ------------------------------------------------------------------ one bug
    def seed_bug(self, conn, arch: dict, created: datetime) -> None:
        r = self.rng
        area = arch["area"]
        project = area.split("\\")[0]
        v = self.make_vars(project, created)
        true_sev = arch["severity"]
        roll = r.random()
        reported_sev = true_sev if roll < 0.7 else (min(4, true_sev + 1) if roll < 0.9 else max(1, true_sev - 1))
        reporter = self.pick(self.by_role["support"]) if r.random() < 0.7 else \
            (self.qa_for(project) if r.random() < 0.67 else self.dev_for(area))
        title = self.fill(self.pick(arch["titles"]), v)
        desc = f"<p>{self.fill(arch['description'], v)}</p>"
        has_pii = arch["key"] != "injection" and r.random() < 0.07
        if has_pii:
            first = self.pick(["anita", "rohan", "maria", "james", "yuki", "omar"])
            desc += "<p>" + self.pick(C.PII_SNIPPETS).format(name_l=first, n7=r.randint(1000000, 9999999),
                                                             n2=r.randint(10, 99)) + "</p>"
        missing = []
        ops = [{"op": "add", "path": "/fields/System.Title", "value": title},
               {"op": "add", "path": "/fields/System.Description", "value": desc},
               {"op": "add", "path": "/fields/System.AreaPath", "value": area},
               {"op": "add", "path": "/fields/System.IterationPath", "value": self.sprint_for(project, created)},
               {"op": "add", "path": "/fields/Microsoft.VSTS.Common.Priority", "value": reported_sev},
               {"op": "add", "path": "/fields/Microsoft.VSTS.Common.Severity", "value": SEV_LABEL[reported_sev]},
               {"op": "add", "path": "/fields/Microsoft.VSTS.Build.FoundIn",
                "value": self.release_for(project, created)},
               {"op": "add", "path": "/fields/Custom.Environment",
                "value": "Production" if r.random() < 0.85 else "Staging"},
               {"op": "add", "path": "/fields/Custom.CustomerImpact", "value": IMPACT[reported_sev]},
               {"op": "add", "path": "/fields/Custom.Blocked", "value": "No"}]
        if arch.get("repro") and r.random() > 0.15:
            steps = self.fill(arch["repro"], v).replace("\n", "<br/>")
            ops.append({"op": "add", "path": "/fields/Microsoft.VSTS.TCM.ReproSteps", "value": f"<div>{steps}</div>"})
        else:
            missing.append("Microsoft.VSTS.TCM.ReproSteps")
        if r.random() > 0.12:
            env = f"{self.pick(['Chrome 130', 'Safari 17', 'Edge 130', 'Android 14 app', 'iOS 18 app'])}; " \
                  f"region {v['region']}; build {self.release_for(project, created)}"
            ops.append({"op": "add", "path": "/fields/Microsoft.VSTS.TCM.SystemInfo", "value": env})
        else:
            missing.append("Microsoft.VSTS.TCM.SystemInfo")
        tags = list(arch.get("tags", []))
        if tags:
            ops.append({"op": "add", "path": "/fields/System.Tags", "value": "; ".join(tags)})
        has_log = arch["key"] != "injection" and r.random() < 0.6
        if has_log:
            att = str(uuid.UUID(int=r.getrandbits(128)))
            ops.append({"op": "add", "path": "/relations/-", "value": {
                "rel": "AttachedFile",
                "url": f"{self.s.public_url}/{C.ORG}/_apis/wit/attachments/{att}?fileName=app.log",
                "attributes": {"name": "app.log", "resourceSize": 0, "comment": "Application log excerpt",
                               "authorizedDate": store.iso(created)}}})
        row, _ = store.apply_patch(conn, self.schema, wid=None, project=project, work_item_type="Bug", ops=ops,
                                   who=self.who(reporter), at=created)
        wid = row["id"]
        if has_log:
            self.write_log(project, wid, arch, created, v)

        truth = {"id": wid, "project": project, "area_path": area, "archetype": arch["key"],
                 "category": arch["category"], "expected_severity": true_sev, "reported_severity": reported_sev,
                 "root_cause": arch["root_cause"], "fix": arch["fix"], "error_signature": arch.get("signature", ""),
                 "is_injection": arch["key"] == "injection", "has_pii": has_pii, "missing_fields": missing,
                 "has_log": has_log, "duplicate_of": None, "created": store.iso(created),
                 "reopened": False, "qa_failed": False, "blocked": False, "escalated": False}
        self.lifecycle(conn, wid, arch, area, project, true_sev, created, truth, v)
        final = store.get_item(conn, self.schema, wid)["fields"]
        truth["final_state"] = final["System.State"]
        self.truth.append(truth)

    def lifecycle(self, conn, wid, arch, area, project, sev, t, truth, v) -> None:
        r = self.rng

        def step(at, who, ops, comment=None) -> bool:
            if at >= END:
                return False
            store.apply_patch(conn, self.schema, wid=wid, project=project, work_item_type="Bug", ops=ops,
                              who=self.who(who), at=at)
            if comment:
                store.add_comment(conn, self.schema, wid, comment, self.who(who), at + timedelta(minutes=2))
            return True

        def st(state, extra=None):
            return [{"op": "replace", "path": "/fields/System.State", "value": state}] + (extra or [])

        dev = self.dev_for(area)
        # --- triage
        t += self.hours("triage", sev)
        triager = self.pick(self.by_role["support"])
        note = self.pick(C.TRIAGE_NOTES).format(area=area, impact=IMPACT[sev].split(" - ")[0], team=C.AREAS[area],
                                                sev=SEV_LABEL[sev])
        dup_of = [x for x in self.open_by_arch[arch["key"]] if x != wid] if arch["key"] != "injection" else []
        if dup_of and r.random() < 0.18:
            if step(t, triager, st("Removed", [{"op": "add", "path": "/fields/System.Reason", "value": "Duplicate"}]),
                    f"Duplicate of #{dup_of[-1]} - same error signature."):
                truth["duplicate_of"] = dup_of[-1]
            return
        if not step(t, triager, st("Triaged"), note):
            self.open_by_arch[arch["key"]].append(wid)
            return
        self.open_by_arch[arch["key"]].append(wid)
        if r.random() < 0.10 and sev > 1:
            t += timedelta(minutes=r.randint(20, 240))
            if step(t, "rahul.verma", [{"op": "replace", "path": "/fields/Microsoft.VSTS.Common.Priority",
                                        "value": sev - 1}],
                    "Escalated by delivery: customer escalation received, raising priority."):
                truth["escalated"] = True
        # --- activate
        t += self.hours("activate", sev)
        if not step(t, dev, st("Active", [{"op": "add", "path": "/fields/System.AssignedTo", "value": self.who(dev).unique_name}])):
            return
        if r.random() < 0.08:
            t += timedelta(hours=r.uniform(2, 30))
            if step(t, dev, [{"op": "replace", "path": "/fields/Custom.Blocked", "value": "Yes"}],
                    self.pick(["Blocked: waiting for production log access approval.",
                               "Blocked: need vendor confirmation before changing integration.",
                               "Blocked: environment unavailable for reproduction."])):
                truth["blocked"] = True
            return
        attempts = 0
        while True:
            # --- resolve
            t += self.hours("resolve", sev)
            next_rel = self.release_for(project, t, offset=1)
            if r.random() < 0.7:
                res_note = f"Root cause: {arch['root_cause']} Fix: {arch['fix']} Target release {next_rel}."
            else:
                res_note = f"Fixed in PR !{r.randint(1200, 1999)}, targeting {next_rel}."
            if not step(t, dev, st("Resolved", [{"op": "add", "path": "/fields/Microsoft.VSTS.Build.IntegrationBuild",
                                                  "value": next_rel}]), res_note):
                return
            if arch["key"] in self.open_by_arch and wid in self.open_by_arch[arch["key"]]:
                self.open_by_arch[arch["key"]].remove(wid)
            # --- QA
            t += self.hours("to_qa", sev)
            qa = self.qa_for(project)
            if not step(t, qa, st("In QA", [{"op": "replace", "path": "/fields/System.AssignedTo", "value": self.who(qa).unique_name}])):
                return
            t += self.hours("verify", sev)
            if attempts == 0 and r.random() < 0.15:
                if not step(t, qa, st("Active", [{"op": "replace", "path": "/fields/System.AssignedTo", "value": self.who(dev).unique_name}]),
                            self.pick(C.QA_FAIL_NOTES)):
                    return
                truth["qa_failed"] = True
                attempts += 1
                continue
            if not step(t, qa, st("QA Verified"), "Verified on staging: original repro no longer occurs."):
                return
            break
        # --- close (deployed)
        t += self.hours("close", sev)
        rm = self.pick(self.by_role["release_manager"])
        if not step(t, rm, st("Closed"), f"Deployed to production in {self.release_for(project, t)}."):
            return
        # --- reopen
        if r.random() < 0.06:
            t += timedelta(hours=r.uniform(24, 120))
            sup = self.pick(self.by_role["support"])
            if step(t, sup, st("Active", [{"op": "replace", "path": "/fields/System.AssignedTo", "value": self.who(dev).unique_name}]),
                    "Customer reports the issue again after the deployment. Reopening."):
                truth["reopened"] = True

    def write_log(self, project: str, wid: int, arch: dict, created: datetime, v: dict) -> None:
        r = self.rng
        path = self.log_dir / project / f"{wid}.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        svc = C.AREAS[arch["area"]].lower()
        t = created - timedelta(minutes=r.randint(5, 50))
        lines = []
        users = ["anita.k@mailbox.example", "r.mehra@inbox.example", "j.smith@mailbox.example"]
        for i in range(r.randint(14, 26)):
            t += timedelta(seconds=r.randint(1, 90))
            ts = t.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            if i % 7 == 5:
                sig = self.fill(arch["signature"], v) if arch.get("signature") else "unexpected error"
                lines.append(f"{ts} ERROR [{svc}] req={r.getrandbits(32):08x} {sig}")
            elif i % 5 == 3:
                lines.append(f"{ts} WARN  [{svc}] slow response {r.randint(800, 9000)} ms "
                             f"client_ip=10.{r.randint(0, 255)}.{r.randint(0, 255)}.{r.randint(1, 254)} "
                             f"user={self.pick(users)}")
            else:
                lines.append(f"{ts} INFO  [{svc}] req={r.getrandbits(32):08x} "
                             f"{self.pick(['GET', 'POST', 'PUT'])} /api/{svc}/{self.pick(['v1', 'v2'])}/"
                             f"{self.pick(['items', 'status', 'orders', 'session'])} 200 {r.randint(12, 400)} ms")
        path.write_text("\n".join(lines) + "\n")

    def stats(self, conn) -> dict:
        rows = conn.execute(f"select project, fields->>'System.State' as state, count(*) as n "
                            f"from {self.schema}.work_items group by 1, 2 order by 1, 2").fetchall()
        updates = conn.execute(f"select count(*) as n from {self.schema}.work_item_updates").fetchone()["n"]
        comments = conn.execute(f"select count(*) as n from {self.schema}.comments").fetchone()["n"]
        return {"by_project_state": {f"{x['project']}/{x['state']}": x["n"] for x in rows},
                "work_items": sum(x["n"] for x in rows), "revisions": updates, "comments": comments,
                "truth": dict(Counter(t["category"] for t in self.truth)),
                "duplicates": sum(1 for t in self.truth if t["duplicate_of"]),
                "reopened": sum(1 for t in self.truth if t["reopened"]),
                "qa_failed": sum(1 for t in self.truth if t["qa_failed"]),
                "blocked": sum(1 for t in self.truth if t["blocked"]),
                "pii": sum(1 for t in self.truth if t["has_pii"]),
                "injection": sum(1 for t in self.truth if t["is_injection"])}


def main() -> None:
    os.environ.setdefault("DEVOPS_MOCK_HOOKS_ENABLED", "false")      # never fire hooks while bulk seeding
    stats = Seeder().run()
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
