"""Certificado propio para https en la red de la casa.

Los navegadores de los celulares solo dejan usar el micrófono en páginas https. La app crea un certificado
autofirmado para la IP de la PC; la primera vez el celular avisa que "no es seguro" y hay que tocar
"Avanzado -> Continuar". No sale nada a internet: el certificado se crea y se queda en esta PC.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
from pathlib import Path


def ensure_cert(folder: Path, ips: list[str]) -> tuple[Path, Path] | None:
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except ImportError:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    cert_p, key_p, info_p = folder / "cert.pem", folder / "key.pem", folder / "cert.json"
    want = sorted(set(ips) | {"127.0.0.1"})
    if cert_p.exists() and key_p.exists() and info_p.exists():
        try:
            if json.loads(info_p.read_text(encoding="utf-8")).get("ips") == want:
                return cert_p, key_p
        except ValueError:
            pass
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "KaraokeH")])
    now = dt.datetime.now(dt.timezone.utc)
    san = [x509.DNSName("localhost")] + [x509.IPAddress(ipaddress.ip_address(ip)) for ip in want]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .sign(key, hashes.SHA256())
    )
    key_p.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
    cert_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    info_p.write_text(json.dumps({"ips": want}), encoding="utf-8")
    return cert_p, key_p
