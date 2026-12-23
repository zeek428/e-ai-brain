-- One-time email links that let a newly invited user set their own login password.
-- Only a keyed digest of the token is stored; the raw token exists only in the email.
CREATE TABLE IF NOT EXISTS auth_password_setup_tokens (
  id text PRIMARY KEY,
  user_id text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash text NOT NULL UNIQUE,
  purpose text NOT NULL DEFAULT 'initial_password_setup',
  created_by text,
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_auth_password_setup_tokens_user_id
  ON auth_password_setup_tokens (user_id);

CREATE INDEX IF NOT EXISTS idx_auth_password_setup_tokens_expires_at
  ON auth_password_setup_tokens (expires_at);
