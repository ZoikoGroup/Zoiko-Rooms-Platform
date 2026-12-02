"""Print the SPKI hash (base64 SHA-256) of the certificate the local production-mode proxy (Caddy) is serving for
app.zoikorooms.com. prodlocal-chrome.ps1 gives it to Chrome so that ONE test window trusts exactly that key.
Caddy's local certificates are short-lived and renewed often, so this is computed fresh each time."""

import base64
import hashlib
import socket
import ssl

from cryptography import x509
from cryptography.hazmat.primitives import serialization

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE  # we only read the certificate; Chrome decides about trusting it
with socket.create_connection(("127.0.0.1", 443), timeout=10) as raw, ctx.wrap_socket(raw, server_hostname="app.zoikorooms.com") as tls:
    der = tls.getpeercert(binary_form=True)
spki = x509.load_der_x509_certificate(der).public_key().public_bytes(
    serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
)
print(base64.b64encode(hashlib.sha256(spki).digest()).decode())
