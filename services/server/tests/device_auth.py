import base64
import hashlib
import secrets
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


class TestDeviceKey:
    """In-memory ECDSA P-256 device keypair for server tests."""

    __test__ = False

    def __init__(self) -> None:
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        pub_der = self.private_key.public_key().public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        self.public_key_b64 = base64.b64encode(pub_der).decode("ascii")

    def sign_proof(
        self,
        method: str,
        path: str,
        token: str,
        timestamp: int | None = None,
        nonce: str | None = None,
    ) -> str:
        ts = int(time.time()) if timestamp is None else timestamp
        n = secrets.token_hex(12) if nonce is None else nonce
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        message = f"{method.upper()}\n{path}\n{ts}\n{n}\n{token_hash}".encode("utf-8")
        sig_der = self.private_key.sign(message, ec.ECDSA(hashes.SHA256()))
        sig_b64url = base64.urlsafe_b64encode(sig_der).rstrip(b"=").decode("ascii")
        return f"{ts}.{n}.{sig_b64url}"

    def auth_headers(self, method: str, path: str, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "X-Device-Proof": self.sign_proof(method, path, token),
        }


def pair_test_device(
    client,
    parent_headers: dict[str, str],
    family_id: str,
    name: str = "Kid phone",
    platform: str = "android",
    child_user_id: str | None = None,
) -> tuple[dict, TestDeviceKey]:
    key = TestDeviceKey()
    payload: dict = {"family_id": family_id, "name": name, "platform": platform}
    if child_user_id is not None:
        payload["child_user_id"] = child_user_id

    code_res = client.post("/api/v1/devices/pairing-code", json=payload, headers=parent_headers)
    assert code_res.status_code == 201, code_res.text
    code = code_res.json()["pairing_code"]

    pair_res = client.post(
        "/api/v1/devices/pair",
        json={"pairing_code": code, "device_name": name, "public_key": key.public_key_b64},
    )
    assert pair_res.status_code == 200, pair_res.text
    return pair_res.json(), key
