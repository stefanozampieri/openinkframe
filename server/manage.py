"""Admin commands, run on the server with the frame's environment loaded:

    set -a; . /etc/gift-frame/<name>.env; set +a
    python manage.py setup-link     one-time link to choose or reset the owner password
    python manage.py invite-link    the current family invite link
"""
import sys

import auth
import config


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "setup-link":
        print(f"{config.PUBLIC_BASE_URL}/setup?code={auth.mint_setup(60)}")
        print("Valid for 60 minutes, one use.", file=sys.stderr)
    elif cmd == "invite-link":
        print(f"{config.PUBLIC_BASE_URL}/join/{auth.guest_code()}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
