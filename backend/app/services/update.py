"""Signed manual update packages (FR-UPD-001/002/003).

Package zip layout:
  manifest.json   {"app": "syftnex-hr-payroll-desktop",
                   "version": "x.y.z",
                   "files": {"<payload path>": "<sha256>", ...},
                   "release_notes": "..."} (optional)
  manifest.sig    Ed25519 signature over the exact manifest.json bytes
                  (raw 64 bytes, or base64 text)
  <payload files> listed in the manifest

The Ed25519 public key is configured by the release process via
HRPAYROLL_UPDATE_PUBLIC_KEY (hex or base64, 32 bytes). No signing or
public key is bundled in this repo; when no key is configured, update
verification/application is refused rather than faked.

Applying an update (admin route) verifies the signature and checksums,
takes a verified pre-migration backup, stages payload files under
data/updates/<version>/ and runs database migrations. Replacing the
installed program files remains the desktop shell/installer's job;
the API reports restart_required and never deletes customer data.
"""

import base64
import binascii
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path, PurePosixPath

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.core.fsperms import ensure_private_dir, write_private_bytes

MAX_PACKAGE_BYTES = 200_000_000
MAX_UNCOMPRESSED_BYTES = 500_000_000
MAX_MANIFEST_BYTES = 1_000_000
MAX_PACKAGE_MEMBERS = 10_000
APP_ID = "syftnex-hr-payroll-desktop"
_CHUNK = 1024 * 1024


def _read_capped(archive: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes:
    """Stream-decompress one member, aborting past ``cap`` bytes
    actually produced (declared sizes alone are not trusted)."""
    if info.file_size > cap:
        raise UpdateError("Update package contents are too large")
    chunks: list[bytes] = []
    total = 0
    with archive.open(info) as stream:
        while True:
            chunk = stream.read(_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > cap:
                raise UpdateError("Update package contents are too large")
            chunks.append(chunk)
    return b"".join(chunks)


def parse_version(version: str) -> tuple[int, int, int]:
    """(major, minor, patch) for a release version; pre-release/build
    suffixes do not raise the numeric version."""
    core = re.split(r"[-+]", version, maxsplit=1)[0]
    parts = core.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise UpdateError("Update manifest version is not a valid release version")
    return (int(parts[0]), int(parts[1]), int(parts[2]))


def ensure_newer_version(
    version: str,
    current_version: str,
    staged_version: str | None = None,
) -> None:
    """Refuse downgrades and replays of the current/staged release."""
    candidate = parse_version(version)
    if candidate <= parse_version(current_version):
        raise UpdateError(
            f"Update {version} is not newer than the installed "
            f"version {current_version}; downgrades and replays are refused"
        )
    if staged_version:
        try:
            staged = parse_version(staged_version)
        except UpdateError:
            staged = None
        if staged is not None and candidate <= staged:
            raise UpdateError(
                f"Update {version} is not newer than the already "
                f"staged version {staged_version}; replay refused"
            )


class UpdateError(ValueError):
    """Update package is invalid, unsigned or cannot be applied."""


def parse_public_key(value: str | None) -> Ed25519PublicKey:
    if not value or not value.strip():
        raise UpdateError(
            "No update public key is configured "
            "(HRPAYROLL_UPDATE_PUBLIC_KEY); signed updates are refused"
        )
    text = value.strip()
    raw: bytes | None = None
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        try:
            raw = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            raw = None
    if raw is None or len(raw) != 32:
        raise UpdateError("Configured update public key is not a 32-byte Ed25519 key")
    return Ed25519PublicKey.from_public_bytes(raw)


def _check_payload_name(name: str) -> None:
    pure = PurePosixPath(name)
    if (
        name in ("manifest.json", "manifest.sig")
        or name.endswith("/")
        or "\\" in name
        or pure.is_absolute()
        or any(part in ("", ".", "..") for part in pure.parts)
    ):
        raise UpdateError(f"Unsafe or unexpected update member: {name!r}")


def verify_update_package(
    raw: bytes,
    public_key_value: str | None,
    current_version: str | None = None,
    staged_version: str | None = None,
) -> tuple[dict[str, object], dict[str, bytes]]:
    """Verify signature + checksums; return (manifest, payload files).

    Only the (capped) manifest and signature are decompressed before
    the Ed25519 signature is verified; payload members are streamed
    with size caps afterwards, so an unsigned crafted package cannot
    expand unbounded in memory. When ``current_version`` is given,
    downgrades/replays are refused.
    """
    public_key = parse_public_key(public_key_value)
    if len(raw) > MAX_PACKAGE_BYTES:
        raise UpdateError("Update package is too large")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_PACKAGE_MEMBERS:
                raise UpdateError("Update package contains too many files")
            names = [info.filename for info in infos]
            if len(names) != len(set(names)):
                raise UpdateError("Update package contains duplicate members")
            if sum(info.file_size for info in infos) > MAX_UNCOMPRESSED_BYTES:
                raise UpdateError("Update package contents are too large")
            if "manifest.json" not in names or "manifest.sig" not in names:
                raise UpdateError("Update package is missing manifest or signature")
            by_name = {info.filename: info for info in infos}
            manifest_bytes = _read_capped(
                archive, by_name["manifest.json"], MAX_MANIFEST_BYTES
            )
            signature = _read_capped(archive, by_name["manifest.sig"], 4096)
            # Signature first: no payload byte is decompressed until
            # the manifest is authenticated.
            signature = _verify_signature(public_key, signature, manifest_bytes)
            manifest = _parse_manifest(manifest_bytes)
            if current_version is not None:
                ensure_newer_version(
                    str(manifest["version"]), current_version, staged_version
                )
            payload: dict[str, bytes] = {}
            remaining = MAX_UNCOMPRESSED_BYTES
            for name in names:
                if name in ("manifest.json", "manifest.sig"):
                    continue
                data = _read_capped(archive, by_name[name], remaining)
                remaining -= len(data)
                payload[name] = data
    except UpdateError:
        raise
    except (zipfile.BadZipFile, KeyError, RuntimeError) as exc:
        raise UpdateError("Update package is corrupt") from exc
    checksums = manifest.get("files")
    if (
        not isinstance(checksums, dict)
        or set(checksums) != set(payload)
        or not all(isinstance(value, str) for value in checksums.values())
    ):
        raise UpdateError("Update manifest does not match package contents")
    for name, data in payload.items():
        _check_payload_name(name)
        if checksums.get(name) != hashlib.sha256(data).hexdigest():
            raise UpdateError("Update integrity check failed (checksum)")
    return manifest, payload


def _verify_signature(
    public_key: Ed25519PublicKey, signature: bytes, manifest_bytes: bytes
) -> bytes:
    if len(signature) != 64:  # allow base64 text form
        try:
            signature = base64.b64decode(signature.strip(), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise UpdateError("Update signature is malformed") from exc
    from cryptography.exceptions import InvalidSignature

    try:
        public_key.verify(signature, manifest_bytes)
    except InvalidSignature as exc:
        raise UpdateError(
            "Update signature verification failed; package refused"
        ) from exc
    return signature


def _parse_manifest(manifest_bytes: bytes) -> dict[str, object]:
    try:
        manifest = json.loads(manifest_bytes)
    except json.JSONDecodeError as exc:
        raise UpdateError("Update manifest is invalid") from exc
    if not isinstance(manifest, dict) or manifest.get("app") != APP_ID:
        raise UpdateError("Update package is not for this application")
    version = manifest.get("version")
    if not isinstance(version, str) or not re.fullmatch(
        r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", version
    ):
        raise UpdateError("Update manifest version is not a valid release version")
    release_notes = manifest.get("release_notes")
    if release_notes is not None and not isinstance(release_notes, str):
        raise UpdateError("Update manifest release_notes must be text")
    return manifest


def stage_update_payload(
    version: str, payload: dict[str, bytes], updates_root: Path
) -> Path:
    """Stage verified payload under data/updates/<version>/ safely."""
    safe_version = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in version)
    if safe_version in ("", ".", ".."):
        raise UpdateError("Unsafe update version")
    destination = (updates_root / safe_version).resolve()
    if not destination.is_relative_to(updates_root.resolve()):
        raise UpdateError("Unsafe update version")
    ensure_private_dir(destination)
    for name, data in payload.items():
        target = (destination / name).resolve()
        if not target.is_relative_to(destination):
            raise UpdateError(f"Unsafe update payload path: {name!r}")
        ensure_private_dir(target.parent)
        write_private_bytes(target, data)
    return destination
