import json
import socket
import time

from argus.security.exceptions import AuditUnavailableError


class AuditLogger:
    """
    Fail-closed Unix socket client.
    Raises AuditUnavailableError (subclass of ArgusSecurityError) if socket unreachable.
    One connection per send() — no persistent connection pooling needed for audit event volume.
    """

    def __init__(self, socket_path: str, timeout_s: float = 5):
        self._timeout = timeout_s
        self._path = socket_path

    def send(self, event: dict) -> None:
        try:
            data = (json.dumps(event, allow_nan=False) + "\n").encode()
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(self._timeout)
                sock.connect(self._path)
                sock.sendall(data)
                with sock.makefile("rb") as stream:
                    if stream.readline(128) != b"OK\n":
                        raise AuditUnavailableError("Audit write not acknowledged")
        except (OSError, ValueError, TypeError) as exc:
            raise AuditUnavailableError(
                "Audit logger socket unavailable or timed out"
            ) from exc

    @staticmethod
    def wait_for_socket(path: str, timeout_s: float = 2.0) -> None:
        """Poll with socket.connect() until the socket is accepting connections.

        Uses a real connection probe rather than os.path.exists() to prevent
        a CI race where the file exists but the server is not yet listening.
        Raises AuditUnavailableError on timeout.
        """
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.connect(path)
                sock.close()
                return
            except (ConnectionRefusedError, FileNotFoundError, OSError):
                time.sleep(0.05)
        raise AuditUnavailableError(f"Logger socket never ready at {path}")
