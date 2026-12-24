"""Windows CurrentUser-only credentials for the optional Claude API mode."""
import ctypes as c
from ctypes import wintypes as w
import os
import re


TARGET = "Jin/ClaudeApi"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2  # Current Windows user, across logons on this PC.


class _Credential(c.Structure):
    _fields_ = [
        ("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
        ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
        ("BlobSize", w.DWORD), ("Blob", c.c_void_p), ("Persist", w.DWORD),
        ("AttributeCount", w.DWORD), ("Attributes", c.c_void_p),
        ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR),
    ]


def _credential_ref(decode=False):
    if os.name != "nt":
        return None
    advapi = c.WinDLL("advapi32", use_last_error=True)
    credential = c.POINTER(_Credential)()
    read, free = advapi.CredReadW, advapi.CredFree
    read.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(type(credential))]
    read.restype = w.BOOL
    free.argtypes, free.restype = [c.c_void_p], None
    if not read(TARGET, CRED_TYPE_GENERIC, 0, c.byref(credential)):
        return None
    try:
        row = credential.contents
        if not row.Blob or not 0 < row.BlobSize <= 2560:
            return None
        if not decode:
            return True
        try:
            raw = c.string_at(row.Blob, row.BlobSize)
            return raw.decode("utf-16-le").rstrip("\x00") or None
        except (UnicodeError, ValueError):
            return None
    finally:
        free(credential)


def valid_api_key(key):
    return isinstance(key, str) and re.fullmatch(r'sk-ant-(?:api[0-9]*|usr)-[A-Za-z0-9_-]{10,500}', key) is not None


def is_registered():
    return _credential_ref() is True


def read_api_key():
    return _credential_ref(decode=True)


def _save(key):
    raw = key.encode("utf-16-le")
    if len(raw) > 2560:
        return False
    blob = c.create_string_buffer(raw)
    try:
        row = _Credential(Type=CRED_TYPE_GENERIC, TargetName=TARGET,
                          BlobSize=len(raw), Blob=c.addressof(blob),
                          Persist=CRED_PERSIST_LOCAL_MACHINE, UserName="Anthropic")
        write = c.WinDLL("advapi32", use_last_error=True).CredWriteW
        write.argtypes, write.restype = [c.POINTER(_Credential), w.DWORD], w.BOOL
        return bool(write(c.byref(row), 0))
    finally:
        c.memset(blob, 0, c.sizeof(blob))


def main():
    import getpass
    import sys
    import warnings
    if os.name != "nt" or not sys.stdin.isatty() or len(sys.argv) != 1:
        print("Run this script without arguments in your own Windows terminal.")
        return 1
    if is_registered():
        print("A key is already registered. Remove Jin/ClaudeApi in Credential Manager before replacing it.")
        return 1
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass("Claude API key (hidden): ").strip()
        except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
            print("Registration canceled.")
            return 1
    if not valid_api_key(key):
        print("No valid Anthropic API key format was entered.")
        return 1
    if not _save(key):
        print("Unable to save the key to Windows Credential Manager.")
        return 1
    print("Claude API key registered in Windows Credential Manager.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
