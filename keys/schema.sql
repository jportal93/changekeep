CREATE TABLE changekeep_keys (
  subject     CHAR(64)     NOT NULL PRIMARY KEY,
  key_id      CHAR(32)     NOT NULL UNIQUE,
  wrapped_key VARCHAR(255) NULL,
  created_at  TIMESTAMP    NOT NULL,
  shredded_at TIMESTAMP    NULL
);
