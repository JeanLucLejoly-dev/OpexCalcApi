from app import create_app
app = create_app()

if __name__ == '__main__':
    import os
    import ssl
    import asyncio
    from cryptography.hazmat.primitives.serialization import (
        pkcs12, Encoding, PrivateFormat, NoEncryption,
    )
    from hypercorn.config import Config
    from hypercorn.asyncio import serve

    CERT_DIR  = os.path.join(os.path.dirname(__file__), "certs")
    PFX_PATH  = os.path.join(CERT_DIR, "opex.pfx")
    PFX_PASS  = b"opex"
    CERT_PATH = os.path.join(CERT_DIR, "opex.crt")
    KEY_PATH  = os.path.join(CERT_DIR, "opex.key")

    # Convert the PFX once to PEM files the SSL layer can load directly.
    if not (os.path.exists(CERT_PATH) and os.path.exists(KEY_PATH)):
        with open(PFX_PATH, "rb") as f:
            key, cert, _extra = pkcs12.load_key_and_certificates(f.read(), PFX_PASS)
        with open(CERT_PATH, "wb") as f:
            f.write(cert.public_bytes(Encoding.PEM))
        with open(KEY_PATH, "wb") as f:
            f.write(key.private_bytes(
                Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption()))

    cfg = Config()
    cfg.bind      = ["0.0.0.0:5000"]
    cfg.certfile  = CERT_PATH
    cfg.keyfile   = KEY_PATH
    cfg.accesslog = "-"
    cfg.errorlog  = "-"
    cfg.loglevel  = "INFO"

    print(" * OpEx Calculator HTTPS server on https://0.0.0.0:5000")
    asyncio.run(serve(app, cfg))