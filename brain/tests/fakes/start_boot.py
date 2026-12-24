"""Starts an app's agent_boot.py in a process of its own for the tests, as the apps do, but trusting the test's key and
with a folder in place of GitHub: start_boot.py <the app's adzim folder> <brain> <public key> <the folder, or "">"""
import importlib.util, io, sys, urllib.error
from pathlib import Path


class Server:
    """plays urllib's opener: a file of the folder, a 404 for one that is not there, no internet without a folder"""
    def __init__(self, folder): self.folder, self.asked = folder, []

    def open(self, request, timeout=None):
        self.asked.append(request.full_url)
        if not self.folder: raise urllib.error.URLError("no internet")
        f = Path(self.folder) / request.full_url.rsplit("/", 1)[1]
        if not f.is_file(): raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)
        return io.BytesIO(f.read_bytes())


def load(app, key, folder):
    spec = importlib.util.spec_from_file_location(f"boot_{abs(hash(str(app)))}", Path(app) / "agent_boot.py")
    boot = importlib.util.module_from_spec(spec); spec.loader.exec_module(boot)
    boot.KEYS, boot.OPENER, boot.FIRST_LOOK, boot.GRACE = (key,), Server(folder), 0, 0.3
    return boot


if __name__ == "__main__":
    app, name, key, folder = sys.argv[1:5]
    sys.exit(load(app, key, folder).main(name))
