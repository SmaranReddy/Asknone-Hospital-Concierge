"""Sign-in with a user ID and a password in place of one-time codes (ADR-025).

Revision ID: 0004
Revises: 0003

- `user_passwords` holds only Argon2id hashes, apart from `users`, so that no query about people can return one. The hospital role (asknone_app)
  has no right on it.
- `claimed_by` is the hospital an account was made for. The administrator there has seen the first password, so no other hospital may let that
  account in. Accounts of the operator have no claim.
- The running service may set a FIRST password. Replacing one takes the owner role (scripts/backend_db.py set-password).
- `login_attempts` limits guessing. `login_codes` goes: nothing uses it any more.

Downgrade brings back an empty `login_codes` and removes every password. Nobody can sign in with a password after that.
"""
import re

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

GUARD = """
CREATE FUNCTION asknone.guard_password() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF current_user = 'asknone_control' AND (OLD.password_hash IS NOT NULL OR (NEW.user_id, NEW.claimed_by) IS DISTINCT FROM (OLD.user_id, OLD.claimed_by)) THEN
        RAISE EXCEPTION 'only the operator can replace a password';
    END IF;
    RETURN NEW;
END $$"""


def _run(sql):
    op.get_bind().exec_driver_sql(re.sub(r"\bTEXT\b(?! COLLATE)", 'TEXT COLLATE "C"', sql))


def upgrade():
    _run("CREATE TABLE asknone.user_passwords (user_id TEXT PRIMARY KEY REFERENCES asknone.users(id) ON DELETE CASCADE, password_hash TEXT CHECK (starts_with(password_hash, '$argon2id$')), "
         "claimed_by TEXT, set_by TEXT NOT NULL, set_at TEXT NOT NULL)")
    _run("CREATE TABLE asknone.login_attempts (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, login_mac TEXT NOT NULL, created_at TEXT NOT NULL)")
    _run("CREATE INDEX ON asknone.login_attempts (login_mac, created_at)")
    _run(GUARD)
    _run("CREATE TRIGGER guard BEFORE UPDATE ON asknone.user_passwords FOR EACH ROW EXECUTE FUNCTION asknone.guard_password()")
    _run("GRANT SELECT, INSERT, UPDATE ON asknone.user_passwords TO asknone_control")
    _run("GRANT SELECT, INSERT, DELETE ON asknone.login_attempts TO asknone_control")
    _run("GRANT USAGE ON ALL SEQUENCES IN SCHEMA asknone TO asknone_control")
    _run("DROP TABLE asknone.login_codes")


def downgrade():
    _run("CREATE TABLE asknone.login_codes (id TEXT PRIMARY KEY, login_mac TEXT NOT NULL, code_mac TEXT, attempts INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, "
         "created_at TEXT NOT NULL, expires_at TEXT NOT NULL)")
    _run("CREATE INDEX ON asknone.login_codes (login_mac, created_at)")
    _run("GRANT SELECT, INSERT, UPDATE ON asknone.login_codes TO asknone_control")
    _run("DROP TABLE asknone.user_passwords")
    _run("DROP TABLE asknone.login_attempts")
    _run("DROP FUNCTION asknone.guard_password()")
