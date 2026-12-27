"""Test-only Google stand-in: an RSA key that signs ID tokens the way Google does, and a
GoogleTokenVerifier that trusts it instead of Google's published certificates. The real
verification checks (signature, audience, issuer, expiry, email_verified) all still run.
Imported by tests and by dev/accounts_mock_server.py; nothing in the app imports it."""
from __future__ import annotations

import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import crypt, jwt

from core.google_identity import GoogleTokenVerifier

CLIENT_ID = 'test-client.apps.googleusercontent.com'


def _keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    public = key.public_key().public_bytes(serialization.Encoding.PEM,
                                           serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return private, public


class FakeGoogle:
    def __init__(self, key_id: str = 'test-key-1'):
        private, self.public = _keypair()
        self.key_id = key_id
        self.signer = crypt.RSASigner.from_string(private, key_id=key_id)
        self.cert_fetches = 0

    def certs(self, force: bool = False):
        self.cert_fetches += 1
        return {self.key_id: self.public}

    def verifier(self, client_id: str = CLIENT_ID) -> GoogleTokenVerifier:
        return GoogleTokenVerifier(client_id, certs=self.certs)

    def token(self, sub: str = '1000001', email: str = 'driver@example.com', **claims) -> str:
        now = int(time.time())
        payload = {'iss': 'https://accounts.google.com', 'aud': CLIENT_ID, 'sub': sub, 'email': email,
                   'email_verified': True, 'name': 'Test Driver', 'picture': 'https://example.com/p.png',
                   'iat': now, 'exp': now + 3600}
        payload.update(claims)
        return jwt.encode(self.signer, payload).decode()
