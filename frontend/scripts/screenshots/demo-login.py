"""Read a demo secret privately and return a login token through the parent pipe only.

Never run directly in a terminal. The screenshot runner consumes stdout in memory.
No database driver, files, or database mutations are used here.
"""
import ctypes
from ctypes import wintypes
import http.client
import json
import os
import sys


def main():
    if sys.stdout.isatty():
        raise RuntimeError("Run only through the screenshot runner's private pipe")
    password = os.environ.get("SCREENSHOT_DEMO_PASSWORD")
    if not password:
        if sys.platform != "win32":
            raise RuntimeError("Configure SCREENSHOT_DEMO_PASSWORD securely")

        class Credential(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                 ctypes.POINTER(ctypes.POINTER(Credential))]
        api.CredReadW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        ptr = ctypes.POINTER(Credential)()
        if not (api.CredReadW("SkillPool/shared-demo-login", 1, 0, ctypes.byref(ptr))
                or api.CredReadW("TeyvatCore/teyvatcore-demo-v1/shared-login", 1, 0, ctypes.byref(ptr))):
            raise RuntimeError("Demo credential unavailable")
        try:
            password = ctypes.string_at(ptr.contents.CredentialBlob,
                                        ptr.contents.CredentialBlobSize).decode("utf-16-le")
        finally:
            api.CredFree(ptr)

    connection = http.client.HTTPConnection("127.0.0.1", 8000, timeout=20)
    try:
        connection.request("POST", "/auth/login", json.dumps({
            "email": "demo.employee001@example.com", "password": password,
        }), {"Content-Type": "application/json"})
        password = None
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError("Demo login failed")
        data = json.loads(response.read())
        employee = data["employee"]
        if employee["email"] != "demo.employee001@example.com" or employee["role"].lower() not in {"manager", "admin"}:
            raise RuntimeError("Unexpected demo identity")
        print(json.dumps({"token": data["access_token"], "employee_id": employee["id"]}))
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Deliberately omit exceptions/HTTP bodies, which could include credentials.
        print("Secure demo authentication failed; check local backend and credential configuration.", file=sys.stderr)
        sys.exit(1)
