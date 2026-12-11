"""Read-only SFTP with a bank-approved pinned public host key."""

import base64
import errno
import fnmatch
import posixpath
import stat
import time
from contextlib import contextmanager
from io import StringIO

import paramiko

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES = 250
TIMEOUT = 12


class FeedError(Exception):
    def __init__(self, code, retryable=False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def host_key(value):
    key_type, separator, key_data = value.strip().partition(" ")
    if not separator or not key_data or len(key_data) > 2048:
        raise FeedError("invalid_host_key")
    try:
        return paramiko.PKey.from_type_string(key_type, base64.b64decode(key_data.strip(), validate=True))
    except ValueError, paramiko.SSHException:
        raise FeedError("invalid_host_key") from None


def private_key(value, passphrase):
    for key_type in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return key_type.from_private_key(StringIO(value), password=passphrase)
        except ValueError, paramiko.SSHException:
            continue
    raise FeedError("invalid_private_key")


@contextmanager
def connect(settings, secret, passphrase):
    pinned = host_key(settings.host_public_key)
    identity = private_key(secret, passphrase)
    try:
        with paramiko.SSHClient() as client:
            address = settings.host if settings.port == 22 else f"[{settings.host}]:{settings.port}"
            client.get_host_keys().add(address, pinned.get_name(), pinned)
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            client.connect(
                settings.host,
                port=settings.port,
                username=settings.username,
                pkey=identity,
                look_for_keys=False,
                allow_agent=False,
                timeout=TIMEOUT,
                banner_timeout=TIMEOUT,
                auth_timeout=TIMEOUT,
                channel_timeout=TIMEOUT,
            )
            with client.open_sftp() as sftp:
                sftp.get_channel().settimeout(TIMEOUT)
                yield sftp
    except paramiko.BadHostKeyException:
        raise FeedError("bank_host_key_mismatch") from None
    except paramiko.AuthenticationException:
        raise FeedError("bank_authentication_failed") from None
    except OSError as error:
        if error.errno in (errno.EACCES, errno.ENOENT):
            raise FeedError("bank_directory_unavailable") from None
        raise FeedError("sftp_connection_or_transfer_failed", retryable=True) from None
    except paramiko.SSHException:
        raise FeedError("sftp_session_or_host_key_rejected") from None


def list_files(sftp, directory, pattern, now):
    files = []
    for index, entry in enumerate(sftp.listdir_iter(directory, read_aheads=1)):
        if index >= 4 * MAX_FILES:
            raise FeedError("remote_directory_entry_limit_exceeded")
        name = entry.filename
        if (
            name not in (".", "..")
            and posixpath.basename(name) == name
            and fnmatch.fnmatchcase(name, pattern)
            and stat.S_ISREG(entry.st_mode or 0)
            and entry.st_mtime is not None
            and entry.st_mtime <= now - 300
        ):
            files.append(entry)
    if len(files) > MAX_FILES:
        raise FeedError("remote_file_limit_exceeded")
    return sorted(files, key=lambda entry: (entry.st_mtime, entry.filename))


def read_file(sftp, directory, entry):
    path = posixpath.join(directory, entry.filename)
    initial = sftp.lstat(path)
    if initial.st_size is None or initial.st_mtime is None or not stat.S_ISREG(initial.st_mode or 0):
        raise FeedError("remote_file_changed", retryable=True)
    if initial.st_size > MAX_FILE_BYTES:
        raise FeedError("statement_file_too_large")
    started = time.monotonic()
    data = bytearray()
    with sftp.open(path, "rb") as remote:
        while chunk := remote.read(256 * 1024):
            data.extend(chunk)
            if len(data) > MAX_FILE_BYTES:
                raise FeedError("statement_file_too_large")
            if time.monotonic() - started > 40:
                raise FeedError("statement_download_timeout", retryable=True)
    final = sftp.lstat(path)
    if (
        not stat.S_ISREG(final.st_mode or 0)
        or len(data) != initial.st_size
        or final.st_size != initial.st_size
        or initial.st_size != entry.st_size
        or initial.st_mtime != entry.st_mtime
        or final.st_mtime != initial.st_mtime
    ):
        raise FeedError("remote_file_changed", retryable=True)
    return bytes(data)
