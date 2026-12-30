"""What the engine asks of Windows (ADR 0042), where POSIX has modes, owners and signals.

* **Who can open a file.** Windows has no ``0600``: a file has an access control list, by
  default its folder's. :func:`make_private` gives a file a list of its own (its owner, the
  system, the administrators), as Python's ``mkdir(mode=0o700)`` does for a folder;
  :func:`access` says who else can read or write one.
* **The memory of a child process** (:func:`memory_of`), for the limits of ADR 0023.
* **What a child process needs**: :data:`SYSTEM_ENV`, without which it can open no socket
  and load no system library, and :data:`NO_WINDOW`, so that it opens no console window.

Only the system's own libraries are called, through ``ctypes``. On other systems the
constants are empty and the functions raise.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

__all__ = ["NO_WINDOW", "SYSTEM_ENV", "Access", "access", "make_private", "memory_of"]


@dataclass(frozen=True, slots=True)
class Access:
    """Who can open a file or a folder besides its owner. The system and the administrators
    do not count: they can open everything (ADR 0021)."""

    owned: bool  # by this user, the administrators or the system
    readable_by_others: bool
    writable_by_others: bool


if sys.platform == "win32":
    import ctypes
    import subprocess
    from ctypes import wintypes

    SYSTEM_ENV: dict[str, str] = {
        name: os.environ[name] for name in ("SYSTEMROOT",) if name in os.environ
    }
    NO_WINDOW: int = subprocess.CREATE_NO_WINDOW

    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _FILE_OBJECT = 1  # SE_FILE_OBJECT
    _OWNER, _DACL, _PROTECTED_DACL = 0x1, 0x4, 0x80000000
    _SDDL_REVISION = 1
    # Protected (nothing inherited); full access for the owner, the system and the
    # administrators: what Python gives a folder made with mode 0700.
    _PRIVATE = "D:P(A;;FA;;;OW)(A;;FA;;;SY)(A;;FA;;;BA)"
    _SYSTEM, _ADMINISTRATORS = "S-1-5-18", "S-1-5-32-544"
    # Stand for the owner, whoever that is.
    _CREATOR_OWNER, _OWNER_RIGHTS = "S-1-3-0", "S-1-3-4"
    # A packaged application needs its user's access as well: it is not another user.
    _PACKAGES = ("S-1-15-2-", "S-1-15-3-")
    _DENIED_TYPES = frozenset({0x1, 0x6, 0xA, 0xC})  # ACCESS_DENIED_*_ACE_TYPE
    _PLAIN_TYPES = frozenset({0x0, 0x9})  # allowed, with the SID right after the mask
    _GENERIC_ALL, _GENERIC_WRITE, _GENERIC_READ = 0x10000000, 0x40000000, 0x80000000
    _READS = 0x1 | _GENERIC_READ | _GENERIC_ALL
    # Write, append, delete a child, delete, change the list or the owner.
    _WRITES = 0x2 | 0x4 | 0x40 | 0x10000 | 0x40000 | 0x80000 | _GENERIC_WRITE | _GENERIC_ALL
    _TOKEN_QUERY, _TOKEN_USER = 0x8, 1
    _QUERY_LIMITED_INFORMATION = 0x1000

    class _Acl(ctypes.Structure):
        _fields_ = (
            ("revision", ctypes.c_ubyte),
            ("reserved1", ctypes.c_ubyte),
            ("size", wintypes.WORD),
            ("count", wintypes.WORD),
            ("reserved2", wintypes.WORD),
        )

    class _Ace(ctypes.Structure):
        _fields_ = (
            ("type", ctypes.c_ubyte),
            ("flags", ctypes.c_ubyte),
            ("size", wintypes.WORD),
            ("mask", wintypes.DWORD),
            ("sid", wintypes.DWORD),  # the SID begins here
        )

    class _MemoryCounters(ctypes.Structure):
        """``PROCESS_MEMORY_COUNTERS_EX``."""

        _fields_ = (
            ("size", wintypes.DWORD),
            ("page_faults", wintypes.DWORD),
            ("peak_working_set", ctypes.c_size_t),
            ("working_set", ctypes.c_size_t),
            ("peak_paged_pool", ctypes.c_size_t),
            ("paged_pool", ctypes.c_size_t),
            ("peak_nonpaged_pool", ctypes.c_size_t),
            ("nonpaged_pool", ctypes.c_size_t),
            ("pagefile", ctypes.c_size_t),
            ("peak_pagefile", ctypes.c_size_t),
            ("private", ctypes.c_size_t),
        )

    _pointer = ctypes.c_void_p
    _out = ctypes.POINTER(ctypes.c_void_p)
    _advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, _out, _out, _out, _out, _out,
    ]  # fmt: skip
    _advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.SetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, _pointer, _pointer, _pointer, _pointer,
    ]  # fmt: skip
    _advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.GetAce.argtypes = [_pointer, wintypes.DWORD, _out]
    _advapi32.ConvertSidToStringSidW.argtypes = [_pointer, _out]
    _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, _out, _pointer,
    ]  # fmt: skip
    _advapi32.GetSecurityDescriptorDacl.argtypes = [_pointer, _pointer, _out, _pointer]
    _advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
    ]  # fmt: skip
    _advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, _pointer, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]  # fmt: skip
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.LocalFree.argtypes = [_pointer]
    _kernel32.K32GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(_MemoryCounters), wintypes.DWORD,
    ]  # fmt: skip

    def _checked(succeeded: int) -> None:
        if not succeeded:
            raise ctypes.WinError(ctypes.get_last_error())

    def _sid(pointer: int | None) -> str:
        text = ctypes.c_void_p()
        _checked(_advapi32.ConvertSidToStringSidW(pointer, ctypes.byref(text)))
        try:
            return ctypes.wstring_at(text.value or 0)
        finally:
            _kernel32.LocalFree(text)

    def _user() -> str:
        """The SID of the user this process runs as."""
        token = wintypes.HANDLE()
        _checked(
            _advapi32.OpenProcessToken(
                _kernel32.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)
            )
        )
        try:
            buffer = ctypes.create_string_buffer(256)  # a SID has at most 68 bytes
            size = wintypes.DWORD()
            _checked(
                _advapi32.GetTokenInformation(
                    token, _TOKEN_USER, buffer, len(buffer), ctypes.byref(size)
                )
            )
            # TOKEN_USER begins with the pointer to the SID.
            return _sid(ctypes.c_void_p.from_buffer(buffer).value)
        finally:
            _kernel32.CloseHandle(token)

    def access(path: Path) -> Access:
        """Who can open ``path``. Raises OSError when its list cannot be read."""
        owner, dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
        error = _advapi32.GetNamedSecurityInfoW(
            str(path), _FILE_OBJECT, _OWNER | _DACL,
            ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(descriptor),
        )  # fmt: skip
        if error:
            raise ctypes.WinError(error)
        try:
            user = _user()
            owned = _sid(owner.value) in {user, _SYSTEM, _ADMINISTRATORS}
            if not dacl.value:  # no list at all: everyone may do everything
                return Access(owned, readable_by_others=True, writable_by_others=True)
            trusted = {user, _SYSTEM, _ADMINISTRATORS, _CREATOR_OWNER, _OWNER_RIGHTS}
            allowed = _allowed_to_others(dacl.value, trusted)
            return Access(
                owned,
                readable_by_others=bool(allowed & _READS),
                writable_by_others=bool(allowed & _WRITES),
            )
        finally:
            _kernel32.LocalFree(descriptor)

    def _allowed_to_others(dacl: int, trusted: set[str]) -> int:
        """All that the list allows to anyone else, in one mask. What only a folder's new
        files would inherit counts too; what a "deny" entry takes back is not subtracted."""
        allowed = 0
        for index in range(_Acl.from_address(dacl).count):
            pointer = ctypes.c_void_p()
            _checked(_advapi32.GetAce(dacl, index, ctypes.byref(pointer)))
            entry = _Ace.from_address(pointer.value or 0)
            if entry.type in _DENIED_TYPES:
                continue
            if entry.type in _PLAIN_TYPES:
                sid = _sid((pointer.value or 0) + _Ace.sid.offset)
                if sid in trusted or sid.startswith(_PACKAGES):
                    continue
            allowed |= entry.mask  # an entry of a kind not known here counts as others'
        return allowed

    def make_private(path: Path) -> None:
        """Only the owner, the system and the administrators may open the file."""
        descriptor, dacl = ctypes.c_void_p(), ctypes.c_void_p()
        present, defaulted = wintypes.BOOL(), wintypes.BOOL()
        _checked(
            _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                _PRIVATE, _SDDL_REVISION, ctypes.byref(descriptor), None
            )
        )
        try:
            _checked(
                _advapi32.GetSecurityDescriptorDacl(
                    descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
                )
            )
            error = _advapi32.SetNamedSecurityInfoW(
                str(path), _FILE_OBJECT, _DACL | _PROTECTED_DACL, None, None, dacl, None
            )
            if error:
                raise ctypes.WinError(error)
        finally:
            _kernel32.LocalFree(descriptor)

    def memory_of(pid: int) -> int | None:
        """The memory the process holds for itself, in or out of RAM, in bytes."""
        handle = _kernel32.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            counters = _MemoryCounters(size=ctypes.sizeof(_MemoryCounters))
            if not _kernel32.K32GetProcessMemoryInfo(
                handle, ctypes.byref(counters), ctypes.sizeof(counters)
            ):
                return None
            return int(counters.private)
        finally:
            _kernel32.CloseHandle(handle)

else:
    SYSTEM_ENV: dict[str, str] = {}
    NO_WINDOW: int = 0

    def access(path: Path) -> Access:
        raise NotImplementedError("Windows only")

    def make_private(path: Path) -> None:
        raise NotImplementedError("Windows only")

    def memory_of(pid: int) -> int | None:
        raise NotImplementedError("Windows only")
