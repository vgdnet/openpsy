from alembic import op

revision = "0002_members"
down_revision = "0001_initial_core"


def upgrade():
    op.execute("""
    CREATE TABLE members (
      username text PRIMARY KEY, display_name text NOT NULL DEFAULT '',
      password text NOT NULL, enabled boolean NOT NULL DEFAULT true
    );
    CREATE TABLE member_sessions (
      digest text PRIMARY KEY, username text NOT NULL REFERENCES members ON DELETE CASCADE,
      expires timestamptz NOT NULL
    );
    CREATE INDEX member_sessions_user ON member_sessions(username);
    CREATE INDEX member_sessions_expiry ON member_sessions(expires);
    """)
