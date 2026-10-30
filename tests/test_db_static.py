"""Static checks on the SQL migrations and seed. Need no database; run everywhere."""

from __future__ import annotations

import re

import pytest

from profit_centres import db

FILES = db.migration_files()
SQL = {p.name: p.read_text(encoding="utf-8") for p in FILES}
ALL = "\n".join(SQL.values())
SEED = db.SYNTHETIC_SEED.read_text(encoding="utf-8")


def strip_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def strip_strings(sql: str) -> str:
    return re.sub(r"'(?:[^']|'')*'", "''", strip_comments(sql))


def test_migrations_are_numbered_without_gaps():
    assert [p.name[:4] for p in FILES] == [f"{i:04d}" for i in range(1, len(FILES) + 1)]


@pytest.mark.parametrize("name", sorted(SQL))
def test_each_migration_is_one_transaction_and_records_itself(name):
    body = strip_comments(SQL[name]).strip()
    assert body.startswith("begin;") and body.endswith("commit;")
    if name.startswith("0001"):
        assert "insert into profit_centres.schema_migrations (version, name) values ('0001'" in body
    else:
        assert f"select profit_centres.begin_migration('{name[:4]}'," in body


def test_money_is_never_floating_point():
    code = strip_strings(ALL).lower()  # comments and quoted text may say "real"; only types count
    for banned in (r"\breal\b", r"\bdouble precision\b", r"\bfloat[48]?\b", r"\bmoney\b"):
        assert not re.search(banned, code), banned
    assert "amount          numeric(18, 2)" in ALL  # expense lines


def test_no_grants_to_anonymous_or_public():
    code = strip_comments(ALL).lower()
    assert not re.search(r"grant[^;]*\bto\s+(anon|public)\b", code)
    assert "revoke all on all tables in schema profit_centres from public" in code
    assert "service_role" not in code


def test_no_wtw_fiscus_or_bank_transaction_storage():
    code = strip_comments(ALL).lower()
    assert not re.search(r"create table\s+profit_centres\.\w*(wise|fiscus|bank_transaction|card_transaction)", code)
    evidence = re.search(r"create table profit_centres\.evidence_references \((.*?)\n\);", ALL, re.S).group(1)
    for column in ("amount", "payee", "made_by", "cardholder", "description", "business_unit"):
        assert not re.search(rf"^\s*{column}\b", evidence, re.M), column


def test_only_expense_lines_can_be_allocated_or_decided():
    assert "expense_line_id uuid not null references profit_centres.expense_lines (id),\n  run_id" in SQL["0006_links_allocations.sql"]
    assert "expense_line_id uuid not null references profit_centres.expense_lines (id),\n  period" in SQL["0005_approvals.sql"]


def test_cost_and_payment_approval_are_separate_tables():
    approvals = SQL["0005_approvals.sql"]
    assert "create table profit_centres.cost_approval_decisions" in approvals
    assert "create table profit_centres.payment_approval_decisions" in approvals
    payment = re.search(r"create table profit_centres\.payment_approval_decisions \((.*?)\n\);", approvals, re.S).group(1)
    assert "expense_line_id" not in payment and "cost_approval" not in payment


def test_approval_history_has_append_only_triggers():
    for table in ("cost_approval_decisions", "payment_approval_decisions", "audit_events"):
        assert re.search(rf"before update or delete on profit_centres\.{table}\s+for each row execute function profit_centres\.forbid_change", ALL)
        assert re.search(rf"before truncate on profit_centres\.{table}\s+for each statement execute function profit_centres\.forbid_change", ALL)


def test_no_delete_or_truncate_is_granted():
    code = strip_comments(ALL).lower()
    for privileges in re.findall(r"grant\s+([^;']*?)\s+on\s", code):  # the privilege list of one statement
        words = set(re.findall(r"[a-z]+", re.sub(r"\(.*?\)", "", privileges)))
        assert not words & {"delete", "truncate", "all"}, privileges


def test_security_definer_functions_pin_their_search_path():
    for match in re.finditer(r"create (?:or replace )?function (\S+)\(.*?\$\$", ALL, re.S):
        header = match.group(0).lower()
        if "security definer" in header:
            assert "set search_path = profit_centres, pg_temp" in header, match.group(1)


def test_every_function_pins_its_search_path_by_the_last_migration():
    """0011: no function may resolve names through the caller's search_path (advisor lint 0011)."""
    pinned, created = set(), set()
    for text in SQL.values():
        for match in re.finditer(r"create (?:or replace )?function (profit_centres\.\w+)\(.*?\$\$", text, re.S):
            created.add(match.group(1))
            (pinned.add if "set search_path = profit_centres, pg_temp" in match.group(0).lower() else pinned.discard)(match.group(1))
        for name in re.findall(r"alter function (profit_centres\.\w+)\([^;]*?set search_path = profit_centres, pg_temp;", text, re.S):
            pinned.add(name)
    assert created and created <= pinned, sorted(created - pinned)


def test_seed_refuses_without_the_development_flag_and_is_synthetic():
    assert "current_setting('profit_centres.allow_synthetic_seed', true)" in SEED and "raise exception" in SEED
    emails = set(re.findall(r"[\w.+-]+@[\w.-]+\.\w+", SEED))
    assert emails and all(e.endswith("@example.test") for e in emails)
    assert set(re.findall(r"'(CC-[A-Z0-9-]+)'", SEED)) <= {"CC-TEST-IT", "CC-TEST-SALES", "CC-TEST-MKT"}
    assert all(name.startswith("SYNTHETIC") for name in re.findall(r"'(SYNTHETIC[^']*|Geidi[^']*)'", SEED))


def test_bad_migration_names_are_refused(tmp_path):
    (tmp_path / "0001_ok.sql").write_text("", encoding="utf-8")
    (tmp_path / "0003_gap.sql").write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="no gaps"):
        db.migration_files(tmp_path)
    (tmp_path / "0003_gap.sql").rename(tmp_path / "0002_Bad-Name.sql")
    with pytest.raises(ValueError, match="NNNN_lower_snake"):
        db.migration_files(tmp_path)


def test_every_view_runs_with_the_callers_rights():
    """A view runs with its owner's rights by default, which bypasses RLS (fixed in 0009)."""
    views = re.findall(r"create (?:or replace )?view (profit_centres\.\w+)", ALL)
    assert views
    for view in views:
        assert re.search(rf"alter view {re.escape(view)} set \(security_invoker = true\)", ALL), view


def test_reporting_role_gets_no_write_privilege():
    reporting = SQL["0009_reporting_access.sql"].lower()
    for privileges in re.findall(r"grant\s+([^;']*?)\s+on\s[^;]*?to profit_centres_reader", reporting):
        assert set(re.findall(r"[a-z]+", privileges)) <= {"usage", "select", "execute"}, privileges


def test_only_the_gateway_may_assert_an_identity():
    """0010: request.jwt.claims is trusted only from logins listed in trusted_claim_logins."""
    hardening = SQL["0010_security_hardening.sql"]
    assert "create table profit_centres.trusted_claim_logins" in hardening
    assert "alter table profit_centres.trusted_claim_logins enable row level security" in hardening
    assert not re.search(r"grant[^;]*trusted_claim_logins", strip_comments(ALL).lower())
    latest = hardening.split("create or replace function profit_centres.current_actor()")[1].split("$$;")[0]
    assert "trusted_claim_logins" in latest and "else session_user::text" in latest


def test_who_columns_are_stamped_by_the_database():
    hardening = SQL["0010_security_hardening.sql"]
    for table, column in (("settlement_links", "proposed_by"), ("revenue_evidence_links", "proposed_by"),
                          ("ownership_assignments", "assigned_by"), ("processing_runs", "operator"),
                          ("user_roles", "granted_by"), ("financial_exceptions", "raised_by")):
        assert f"('{table}', '{column}')" in hardening, table


def test_migrations_that_create_functions_revoke_public_execute():
    """PostgreSQL grants EXECUTE to PUBLIC by default and that cannot be undone per schema (0010 F5),
    so from 0010 on every migration that creates a function must revoke it after creating it."""
    for name, text in SQL.items():
        if int(name[:4]) < 10 or not re.search(r"create (or replace )?function", text):
            continue
        last_create = max(m.end() for m in re.finditer(r"create (or replace )?function", text))
        revoke = text.rfind("revoke all on all functions in schema profit_centres from public")
        assert revoke > last_create, name
