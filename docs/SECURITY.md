# Security: data encryption, backups, throttling, permissions

This describes what the backend actually does today, including its
limits. It is not a claim that the database as a whole is encrypted.

## Database encryption (item 1)

**SQLCipher was evaluated and not adopted in this pass.** There is no
SQLCipher driver in the locked environment; shipping one means a new
native binary wheel (`sqlcipher3`) inside the PyInstaller onefile
sidecar for every target OS, replacing every raw `sqlite3` connection
(backup verification, migration stamping, restore checks) with the
SQLCipher DB-API, and reworking backup/restore/migration around a
database file plain SQLite tooling can no longer inspect. That
packaging risk could not be verified for the Windows build from the
Linux build machine.

Instead, **sensitive columns are encrypted at the application layer**
with AES-256-GCM (`app/core/encryption.py`,
`app/db/encrypted_types.py`), transparently via SQLAlchemy type
decorators. Stored form: `enc:v1:<base64url(nonce || ciphertext)>`,
with `table.column` as additional authenticated data, so ciphertext
cannot be transplanted between columns.

Encrypted: company address/phone/email; employee phone, email, CNIC,
address, bank details, emergency contact; salary structure basic and
component amounts; attendance notes and correction reasons; leave
notes; payroll company-contact snapshot; payroll line bank snapshot,
basic/gross/deductions/net amounts and payment reference; payroll
line component amounts; adjustment description and amount.

**Not encrypted** (readable in the database file): employee/company
names, employee codes, departments, designations, dates, statuses,
attendance/leave/payroll structure, usernames, password hashes
(PBKDF2), session-token hashes, audit summaries, notification text.
Anyone who can read `hr_payroll.db` can see who works there and when;
they cannot read salaries, CNICs, bank details or contact details
without the data key. Search/sort/reporting keep working because the
searchable fields are the plaintext ones.

Existing plaintext databases are migrated in place at startup (and by
`python -m app.migrate`): a verified automatic backup is taken first,
then every plaintext sensitive value is encrypted in one transaction.
The migration is idempotent. No table rebuild is needed: ciphertext
is TEXT and SQLite affinity stores it losslessly in the existing
VARCHAR/INTEGER columns.

### Data key management

One random 32-byte key per installation, resolved in this order:

1. `HRPAYROLL_DATA_KEY` environment variable (base64/hex, operator
   managed). Never put it in the config file.
2. OS credential store via `keyring` (Windows Credential Manager,
   macOS Keychain, Linux Secret Service). The entry is named by a
   random key id in `data/.key-id` (not secret), so multiple data
   directories do not share a key.
3. Fallback file `data/.data-key`, mode `0600` in the `0700` data
   directory (user-only ACL on Windows).

`HRPAYROLL_KEY_STORE=auto|file|keyring` controls this; `keyring`
fails closed instead of falling back silently.

Honest limits:

- The **key-file fallback protects against a leaked database or
  backup file on its own, not against theft of the whole data
  directory** (key and data travel together). The OS credential
  store is the stronger option and is used whenever available.
- If a key id exists but the key cannot be found, startup **fails
  closed** with an explanatory error; a new key is never silently
  generated over existing encrypted data.
- **Losing the key makes encrypted columns and automatic backups
  unrecoverable.** There is no key escrow and no rotation tooling yet
  (rotation would require re-encrypting every value; not implemented).
- An existing key file is not migrated into the OS store later.
- The running process holds the key in memory; a same-user local
  attacker with process/debug access is out of scope, as with any
  local desktop app.

## Backups (item 2)

The database copy inside every backup has its sensitive columns
**decrypted**, so backups are portable; confidentiality comes from
encrypting the whole backup:

- **Automatic backups** (scheduled, destination-folder copies, safety
  backup before restore, pre-migration, pre-update) are always
  encrypted with the installation data key (`.zip.enc`,
  `encrypted-backup-key-1` container) and verified by re-reading.
  They restore without a passphrase **on an installation that has
  that data key**; elsewhere restore fails with a clear error.
- **Manual download** without a passphrase is a plain zip — an
  explicit user choice; it contains readable sensitive data and must
  be stored accordingly. With a passphrase it is AES-256-GCM +
  scrypt encrypted and portable to any installation.
- On restore, sensitive columns are re-encrypted under the restoring
  installation's key before anyone signs in; failure rolls the
  restore back.

Keep at least one passphrase backup somewhere safe: it is the only
backup that survives loss of the machine/data key.

## Login throttling (item 4)

Failed sign-ins are rows in `login_attempts`, not process memory, so
restarting the backend does not reset the lockout. Limits over a
sliding 5-minute window: 10 failures per username and 30 failures
globally (rotating usernames does not bypass it). Expired rows are
deleted on every login attempt; attempts while throttled are not
recorded, so probing cannot extend the lockout indefinitely. A
successful sign-in clears that username's failures. Limit: someone
with write access to the database file can delete the rows —
throttling slows guessing through the API, nothing more.

## Payroll finalize atomicity (item 5)

`payroll_runs.version` is an optimistic-locking counter. Finalize is
one atomic conditional
`UPDATE ... SET status='finalized', version=version+1 WHERE id=? AND
status='draft' AND version=?`; exactly one concurrent request wins,
the loser gets 409 (or the stored idempotent response for a replayed
Idempotency-Key) and writes no snapshot/notification/audit.
Recompute and one-time-item changes claim the draft the same way, so
a finalize cannot interleave with a draft edit. `PRAGMA
busy_timeout=5000` makes concurrent writers serialize instead of
erroring. Snapshots/audit/notification are in the same transaction as
the claim, so a later failure rolls the claim back.

## Filesystem permissions (item 6)

POSIX: data directories (`data/`, `files/`, `backups/`, `logs/`,
`updates/`, config dir) are `0700`, data files (database + WAL/SHM,
key file, config, backups, uploaded/staged files, log) are `0600`,
pre-existing loose permissions are healed, and the process umask is
set to `077` so SQLite/logger-created files are private from birth.
The user-chosen backup destination folder itself is not chmodded;
backup files written into it are `0600`.

Windows has no POSIX modes: the equivalent user-only ACL is applied
with `icacls /inheritance:r /grant:r <user>:(OI)(CI)F` (dirs) /
`<user>:F` (files), guarded and best-effort — if `icacls` is missing
or fails, a warning is logged and the inherited ACL (typically the
per-user profile ACL) remains. **This path is unit-tested for the
command shape only; it has not been run on Windows.**

## Logging (item 7)

`data/logs/app.log` uses `RotatingFileHandler`: 5 MB per file, 5
rotated files kept, owner-only permissions. Logs must never contain
passwords, passphrases, CNIC/bank details or the data key (existing
audit/log callers follow this; keep it that way).
