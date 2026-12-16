#!/usr/bin/env python3
"""Sign firmware builds for over-the-air update.

  python tools/ota.py keygen
      Create a signing key (once). Prints the OTA_PUBLIC_KEY line for
      eink_frame/config.h. Keep the private key file safe and private:
      whoever has it can put firmware on your frames.

  python tools/ota.py sign <firmware.bin>
      Sign a compiled build. Writes frame-<N>.bin and frame-<N>.sig into
      firmware_out/, where N is FW_VERSION from eink_frame/version.h.
      Copy both files into the server's FIRMWARE_DIR to publish.

Needs:  pip install cryptography
"""
import argparse
import os
import re
import shutil
import sys

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_KEY = os.path.join(ROOT, "ota_key.local.pem")


def public_define(private):
    pem = private.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")
    return '#define OTA_PUBLIC_KEY "' + pem.replace("\n", "\\n") + '"'


def load_key(path):
    with open(path, "rb") as f:
        return serialization.load_pem_private_key(f.read(), password=None)


def keygen(args):
    if os.path.exists(args.key):
        sys.exit(f"{args.key} already exists. Refusing to overwrite it: frames "
                 "flashed with the old key would stop accepting updates.")
    private = ec.generate_private_key(ec.SECP256R1())
    with open(args.key, "wb") as f:
        f.write(private.private_bytes(serialization.Encoding.PEM,
                                      serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    print(f"Private key written to {args.key}  (keep it private, back it up)\n")
    print("Add this line to eink_frame/config.h, then flash over USB once:\n")
    print(public_define(private))


def pubkey(args):
    print(public_define(load_key(args.key)))


def read_version():
    with open(os.path.join(ROOT, "eink_frame", "version.h"), encoding="utf-8") as f:
        m = re.search(r"#define\s+FW_VERSION\s+(\d+)", f.read())
    if not m:
        sys.exit("FW_VERSION not found in eink_frame/version.h")
    return int(m.group(1))


def sign(args):
    version = args.version or read_version()
    private = load_key(args.key)
    with open(args.bin, "rb") as f:
        image = f.read()
    if not image or image[0] != 0xE9:
        sys.exit(f"{args.bin} does not look like an ESP32 app image")
    # must match otaInstall() in eink_frame/ota.ino
    message = f"giftframe-fw:{version}:".encode("ascii") + image
    sig = private.sign(message, ec.ECDSA(hashes.SHA256()))
    os.makedirs(args.out, exist_ok=True)
    out_bin = os.path.join(args.out, f"frame-{version}.bin")
    out_sig = os.path.join(args.out, f"frame-{version}.sig")
    shutil.copyfile(args.bin, out_bin)
    with open(out_sig, "w", encoding="ascii", newline="\n") as f:
        f.write(sig.hex() + "\n")
    print(f"Build {version}: {len(image)} bytes")
    print(f"  {out_bin}\n  {out_sig}")
    print("Copy both files into the server's FIRMWARE_DIR to publish.")


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--key", default=DEFAULT_KEY, help="private key file")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen").set_defaults(fn=keygen)
    sub.add_parser("pubkey").set_defaults(fn=pubkey)
    s = sub.add_parser("sign")
    s.add_argument("bin")
    s.add_argument("--version", type=int, default=0)
    s.add_argument("--out", default=os.path.join(ROOT, "firmware_out"))
    s.set_defaults(fn=sign)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
