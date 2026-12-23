"""Makes the key pair that signs the brain's releases (RELEASING.md), and gives the private key straight to GitHub:

  python release/make_key.py

The private key goes to `gh secret set` through a pipe. It is not shown, not written to a file and not on any command
line, and GitHub never shows it again. Only the public key is printed: it goes into KEYS in brain/agent_boot.py."""
import argparse, base64, os, subprocess

import signing

REPO, ENVIRONMENT = "Adzimmm/adzim-agent", "brain-release"


def gh(*args, given=b""):
    try: r = subprocess.run(["gh", "secret", *args, "--env", ENVIRONMENT, "-R", REPO], input=given, capture_output=True)
    except FileNotFoundError: raise SystemExit("GitHub's command-line tool (gh) is not on this computer.")
    if r.returncode: raise SystemExit(f"gh secret {args[0]} failed: {r.stderr.decode(errors='replace').strip()[-300:]}")
    return r.stdout.decode(errors="replace")


def main(argv=None):
    a = argparse.ArgumentParser(description="Makes the key pair that signs the brain's releases.")
    a.add_argument("--dry-run", action="store_true", help="make a pair, test it and throw it away; GitHub is not asked anything")
    a.add_argument("--replace", action="store_true", help="put the new key in place of the one GitHub has (the old one is then lost)")
    a = a.parse_args(argv)
    if not a.dry_run and not a.replace and any(l.split("\t")[0].strip() == signing.SECRET for l in gh("list").splitlines()):
        raise SystemExit("GitHub has a signing key already. Read \"Replacing the key\" in RELEASING.md before using --replace.")
    seed = os.urandom(32)
    public = signing.public(seed)
    if not signing.boot.verify(public, b"test", signing.sign(seed, b"test")): raise SystemExit("The new key does not work. Nothing was stored.")
    if not a.dry_run: gh("set", signing.SECRET, given=base64.b64encode(seed))
    del seed
    print("Dry run: this key was thrown away. Do not use it." if a.dry_run else
          f"The private key is now the secret {signing.SECRET} of the environment {ENVIRONMENT} in {REPO}.")
    print(f"\nThe public key, for KEYS in brain/agent_boot.py:\n\n  {base64.b64encode(public).decode()}\n")


if __name__ == "__main__":
    main()
