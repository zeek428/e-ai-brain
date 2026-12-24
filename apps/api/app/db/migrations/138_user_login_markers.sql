-- Record when and how each user most recently signed in, so administrators
-- can tell whether an invited user has actually entered the system.
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_method text;

CREATE INDEX IF NOT EXISTS idx_users_last_login_at
  ON users (last_login_at DESC NULLS LAST);
