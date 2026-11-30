"""Deliver synthetic QA codes to private local files. No network provider."""
import hmac
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile

from ops.qa.qa42_mobile_login import ACCOUNTS


class PhoneOutbox:
    phones = frozenset(ACCOUNTS)

    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        if self.directory.is_relative_to(Path(__file__).resolve().parents[2]):
            raise ValueError("Keep QA codes outside the checkout")
        self.directory.mkdir(mode=0o700)

    def start(self, phone, *, env):
        pending = None
        try:
            with NamedTemporaryFile(mode="w", dir=self.directory, delete=False) as output:
                pending = Path(output.name)
                output.write(f"{secrets.randbelow(1000000):06d}\n")
            pending.replace(self.directory / ACCOUNTS[phone])
        except OSError as exc:
            raise ValueError("QA code delivery unavailable") from exc
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)

    def check(self, phone, code, *, env):
        try:
            expected = (self.directory / ACCOUNTS[phone]).read_text().strip()
        except OSError as exc:
            raise ValueError("QA code delivery unavailable") from exc
        return hmac.compare_digest(expected, code)
