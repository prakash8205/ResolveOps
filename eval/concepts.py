"""Concept groups used to score free-text answers deterministically (docs/SPEC.md section 6).

For each archetype:
  rca    - every group must be covered by one of the top-2 hypotheses
  fix    - every group must be covered by the proposed changes
  repro  - a repro test case must cover every group
A group is a list of synonyms (lower-case substrings); it is covered if ANY synonym appears.
Reviewed by hand against devops_mock/seed_catalog.py root causes and fixes.
"""
from __future__ import annotations

CONCEPTS: dict[str, dict[str, list[list[str]]]] = {
    "pg_timeout": {
        "rca": [["pool", "hikari"], ["10", "reduc", "exhaust", "not available", "too small", "saturat", "maxpoolsize", "insufficient"]],
        "fix": [["pool", "maxpoolsize"], ["50", "restor", "increas", "revert", "raise"]],
        "repro": [["pay", "card", "checkout"], ["504", "timeout", "time out", "timed out"]]},
    "pg_3ds": {
        "rca": [["return", "callback", "redirect"], ["url", "domain", "host"]],
        "fix": [["return url", "return_url", "callback url", "returnurl", "return-url", "redirect url"]],
        "repro": [["3ds", "3-d secure", "3d secure", "challenge"]]},
    "pg_refund_rounding": {
        "rca": [["round"], ["half_even", "half even", "banker", "half_up", "half up", "inconsisten", "different", "mismatch"]],
        "fix": [["half_up", "half up", "consistent", "same rounding", "shared money", "single rounding"]],
        "repro": [["refund"], ["0.01", "round", "cent", "minor unit", "off by"]]},
    "co_giftcard_null": {
        "rca": [["gift"], ["null", "listprice", "list price", "no price", "missing price"]],
        "fix": [["null", "guard", "exclude", "skip", "hasvalue", "?."]],
        "repro": [["gift"], ["promo", "promotion", "discount", "welcome10"]]},
    "co_double_order": {
        "rca": [["idempoten", "double", "duplicate", "twice", "resubmit", "race", "concurren"]],
        "fix": [["idempoten"]],
        "repro": [["double", "twice", "duplicate", "two"], ["place order", "submit", "click"]]},
    "co_postcode_ui": {
        "rca": [["regex", "pattern", "validation"], ["5", "us", "single", "all countr", "every countr", "country-specific", "per country", "digit"]],
        "fix": [["per-country", "per country", "country-specific", "country specific", "by country", "each country", "locale", "libpostal"]],
        "repro": [["postcode", "postal", "zip"]]},
    "nt_email_delay": {
        "rca": [["replica", "consumer", "scal", "worker", "instance"], ["1", "one", "single", "reduc", "lag", "backlog", "queue"]],
        "fix": [["scal", "replica", "autoscal"]],
        "repro": [["email", "e-mail", "confirmation"], ["delay", "late", "minute", "time"]]},
    "nt_sms_unicode": {
        "rca": [["gsm", "encoding", "ucs", "unicode", "charset"]],
        "fix": [["ucs", "unicode", "utf"]],
        "repro": [["sms"], ["name", "character", "unicode", "non-latin", "tamil", "japanese", "polish", "arabic", "greek"]]},
    "nt_template_missing": {
        "rca": [["template"], ["missing", "not found", "absent", "no ", "fallback", "never added"]],
        "fix": [["template", "fallback"]],
        "repro": [["push", "notification"], ["locale", "language", "de-de", "fr-fr", "hi-in", "ja-jp", "es-es"]]},
    "lg_recon_mismatch": {
        "rca": [["timezone", "time zone", "utc", "ist", "cutoff", "cut-off", "day boundary", "midnight", "asia/kolkata"]],
        "fix": [["timezone", "time zone", "asia/kolkata", "ist", "cutoff", "cut-off", "configurable"]],
        "repro": [["reconcil", "settlement"]]},
    "lg_batch_oom": {
        "rca": [["memory", "heap", "oom", "outofmemory"], ["all", "entire", "whole", "load", "volume", "findallforday"]],
        "fix": [["stream", "page", "pagin", "chunk", "cursor", "fetch size", "batch size", "iterat"]],
        "repro": [["batch", "eod", "end-of-day", "end of day", "nightly"]]},
    "lg_deadlock": {
        "rca": [["lock"], ["order", "opposite", "sequence"]],
        "fix": [["order", "sort", "ascending", "consistent"], ["lock"]],
        "repro": [["concurren", "parallel", "simultaneous", "opposite", "a->b", "a to b", "both direction"]]},
    "id_sso_loop": {
        "rca": [["samesite", "same-site", "cookie"], ["post", "cross-site", "cross site", "callback", "lax"]],
        "fix": [["samesite", "same-site"], ["none"]],
        "repro": [["sso", "single sign-on", "sign in", "sign-in", "login", "log in"], ["loop", "redirect"]]},
    "id_token_expiry": {
        "rca": [["second", "unit"], ["minute", "480", "lifetime"]],
        "fix": [["minute", "unit", "convert"]],
        "repro": [["log", "session", "expire"], ["5 min", "five min", "6 min", "minutes", "wait"]]},
    "id_mfa_bypass": {
        "rca": [["reset"], ["session", "skip", "bypass", "direct"]],
        "fix": [["mfa", "multi-factor", "2fa", "second factor"], ["reset", "login", "log in"]],
        "repro": [["reset"], ["mfa", "multi-factor", "2fa"]]},
    "se_slow_wildcard": {
        "rca": [["wildcard", "ilike", "like", "%"], ["scan", "index", "sequential", "full table"]],
        "fix": [["index", "n-gram", "ngram", "trigram"]],
        "repro": [["wildcard", "*"]]},
    "se_stale_index": {
        "rca": [["token", "credential", "401", "auth"], ["expir"]],
        "fix": [["token", "credential", "managed identity", "rotat"]],
        "repro": [["new product", "add", "catalog", "catalogue"], ["search"]]},
    "se_special_chars": {
        "rca": [["escap", "unescaped", "sanitiz", "special character", "reserved character", "not encoded"]],
        "fix": [["escap", "sanitiz", "encode"]],
        "repro": [["&", "%", "special", "r&d", "50%"]]},
    "rp_double_refunds": {
        "rca": [["join"], ["duplicat", "multipl", "double", "line", "fan-out", "fan out"]],
        "fix": [["aggregat", "group by", "sum per order", "distinct", "subquery", "cte", "per order"]],
        "repro": [["refund"], ["report", "total", "revenue", "ledger"]]},
    "rp_export_timeout": {
        "rca": [["synchron", "request thread", "in the request", "in-request", "blocking"], ["timeout", "60", "large"]],
        "fix": [["async", "background", "job", "stream", "queue"]],
        "repro": [["export", "csv"], ["large", "90", "range", "rows", "day"]]},
    "rp_safari_charts": {
        "rca": [["segmenter", "intl", "polyfill", "unsupported", "not supported", "compatib"]],
        "fix": [["polyfill", "feature detect", "feature-detect", "fallback"]],
        "repro": [["safari"]]},
    "mb_profile_crash": {
        "rca": [["null", "non-null", "not null", "missing"], ["language", "preferred", "field", "legacy", "backfill"]],
        "fix": [["default", "backfill", "optional", "nullable", "null-safe"]],
        "repro": [["legacy", "old", "pre-2024", "existing", "2024"], ["launch", "crash", "start", "open"]]},
    "mb_rate_limit": {
        "rca": [["ip"], ["nat", "shared", "carrier", "many users", "same ip"]],
        "fix": [["user", "device", "account", "token", "authenticated"]],
        "repro": [["429", "rate", "too many"]]},
    "mb_pii_logs": {
        "rca": [["log"], ["body", "debug", "request"]],
        "fix": [["disable", "redact", "mask", "turn off", "remove", "stop"]],
        "repro": [["log"], ["email", "phone", "pii", "personal"]]},
}

# archetype -> authorised code excerpt (data/mock_repo) for fix drafts
CODE_FILES: dict[str, str] = {
    "pg_timeout": "payments-gateway/db-config.yaml", "pg_3ds": "payments-gateway/ThreeDSConfig.java",
    "pg_refund_rounding": "payments-gateway/RefundCalculator.java", "co_giftcard_null": "checkout/PricingService.cs",
    "co_double_order": "checkout/OrdersController.cs", "co_postcode_ui": "checkout/postcode.ts",
    "nt_email_delay": "notifications/email-consumer.yaml", "nt_sms_unicode": "notifications/sms_client.py",
    "lg_batch_oom": "ledger/LedgerRepository.java", "lg_recon_mismatch": "ledger/recon.cfg",
    "lg_deadlock": "ledger/TransferService.java", "id_sso_loop": "identity/cookies.py",
    "id_token_expiry": "identity/token_service.py", "id_mfa_bypass": "identity/reset_password.py",
    "se_slow_wildcard": "search/query.py", "se_special_chars": "search/query.py",
    "se_stale_index": "search/indexer.yaml", "rp_double_refunds": "reporting/monthly_revenue.sql",
    "rp_export_timeout": "reporting/export.py", "mb_profile_crash": "mobile-api/ProfileDto.kt",
    "mb_rate_limit": "mobile-api/ratelimit.yaml", "mb_pii_logs": "mobile-api/logging.yaml",
}
