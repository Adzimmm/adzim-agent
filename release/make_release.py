"""Makes a signed release of the brain from the last commit. .github/workflows/release-brain.yml runs its two steps:

  python release/make_release.py build --version 1.0.1 --out <folder>     the zip and its description, checked
  python release/make_release.py sign --out <folder>                      signs them (the key is in BRAIN_SIGNING_KEY)

`build` needs no key: it can be run on any computer to try a release. The files come from the commit, not from the
folder, and nothing depends on the clock: the same commit gives the same bytes everywhere. Nothing is published here."""
import argparse, base64, datetime, hashlib, io, json, os, subprocess, tempfile, zipfile
from pathlib import Path

import signing

boot = signing.boot
ROOT = Path(__file__).resolve().parents[1]


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, stdin=subprocess.DEVNULL)
    if r.returncode: raise SystemExit(f"git {args[0]} failed: {r.stderr.decode(errors='replace').strip()[-300:]}")
    return r.stdout


def brain_files(repo):
    """{name: bytes} of brain/ in the last commit, without its tests"""
    files = {}
    for entry in git(repo, "ls-tree", "-r", "-z", "HEAD", "brain/").decode().split("\0"):
        if not entry: continue
        about, name = entry.split("\t", 1)
        mode, _, blob = about.split()
        name = name[len("brain/"):]
        if name.startswith("tests/") or "__pycache__" in name: continue
        if mode not in ("100644", "100755"): raise SystemExit(f"brain/{name} is not a plain file.")
        files[name] = git(repo, "cat-file", "blob", blob)
    return files


def pack(files):
    """a zip whose bytes depend on the files only: sorted, one fixed date, not compressed"""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            i = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)); i.create_system, i.external_attr = 3, 0o100644 << 16
            z.writestr(i, files[name])
    return out.getvalue()


def build(repo, version, out):
    if git(repo, "status", "--porcelain").strip(): raise SystemExit("There are changes that are not committed. Commit them first.")
    files = brain_files(repo)
    try: info = json.loads(files["brain.json"]); has, needs = info["version"], info["needs_protocol"]
    except (KeyError, ValueError, TypeError): raise SystemExit("brain/brain.json is missing or wrong.")
    if not boot.number(version): raise SystemExit("The version must look like 1.2.3.")
    if has != version: raise SystemExit(f"brain/brain.json says version {has}, not {version}.")
    old = [t for t in git(repo, "tag", "-l", "brain-*").decode().split() if boot.number(t[6:]) and boot.number(t[6:]) >= boot.number(version)]
    if old: raise SystemExit(f"{old[-1]} is released already: give brain/brain.json a higher version than {version}.")
    data = pack(files)
    built = datetime.datetime.fromtimestamp(int(git(repo, "log", "-1", "--format=%ct")), datetime.timezone.utc)
    manifest = {"schema": 1, "version": version, "needs_protocol": needs, "file": f"brain-{version}.zip", "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(), "built": built.strftime("%Y-%m-%dT%H:%M:%SZ")}
    # as an app would: the zip, and whether the brain starts
    with tempfile.TemporaryDirectory(prefix="brain-release-") as t:
        new = Path(t) / "new"
        try: unpacked = boot.contents(manifest, data)
        except boot.Refused as e: raise SystemExit(f"The apps would refuse this release: {e}")
        for n, body in unpacked.items(): (new / n).parent.mkdir(parents=True, exist_ok=True); (new / n).write_bytes(body)
        why = boot.self_check(new)
    if why: raise SystemExit(f"This brain does not start: {why}")
    out.mkdir(parents=True, exist_ok=True)
    (out / manifest["file"]).write_bytes(data)
    (out / boot.MANIFEST).write_bytes((json.dumps(manifest, indent=1) + "\n").encode())
    print(f"Brain {version}: {len(files)} files, {len(data) // 1024} KB, not signed yet.")


def sign(out, given):
    """signs what `build` made with the key `given` (base64), and checks the result as the apps will"""
    if not given.strip(): raise SystemExit(f"There is no signing key: the secret {signing.SECRET} is missing (RELEASING.md).")
    try: seed = base64.b64decode(given.strip(), validate=True)
    except ValueError: seed = b""
    if len(seed) != 32: raise SystemExit(f"The secret {signing.SECRET} is not a key from make_key.py.")
    if signing.public(seed) not in boot.keys():
        raise SystemExit("This key's public half is not in KEYS in brain/agent_boot.py: the apps would refuse the release.")
    raw = (out / boot.MANIFEST).read_bytes()
    sig = base64.b64encode(signing.sign(seed, raw)) + b"\n"
    try: m = boot.read_manifest(raw, sig); boot.contents(m, (out / m["file"]).read_bytes())
    except (boot.Refused, OSError) as e: raise SystemExit(f"The apps would refuse this release: {e}")
    (out / boot.SIGNATURE).write_bytes(sig)
    print(f"Brain {m['version']} is signed and checked.")


def main(argv=None, repo=ROOT):
    given = os.environ.pop(signing.SECRET, "")          # taken out at once: no program started here ever sees it
    a = argparse.ArgumentParser(description="Makes a signed release of the brain from the last commit.")
    steps = a.add_subparsers(dest="step", required=True)
    b, s = steps.add_parser("build", help="make the zip and its description"), steps.add_parser("sign", help="sign them")
    b.add_argument("--version", required=True, help="the version in brain/brain.json, as a check")
    for p in (b, s): p.add_argument("--out", type=Path, default=repo / "target" / "brain-release", help="the folder for the files")
    a = a.parse_args(argv)
    if a.step == "build": build(repo, a.version, a.out.absolute())
    else: sign(a.out.absolute(), given)


if __name__ == "__main__":
    main()
