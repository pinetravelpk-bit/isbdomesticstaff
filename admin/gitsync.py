"""Keep the live site folder and GitHub in step.

Every change made in the admin panel runs inside `Repo.transaction()`:
  1. bring the folder up to date with GitHub (scheduled blog posts and other pushes),
  2. apply the change and rebuild the site,
  3. commit and push it to GitHub, so the next deploy keeps it.
If someone else pushed in between, the change is re-applied on top and pushed again.
"""
import fcntl
import os
import subprocess
from contextlib import contextmanager


class GitError(Exception):
    pass


class Repo:
    def __init__(self, root, remote_url=None, branch="main", ssh_key=None, known_hosts=None,
                 enabled=True, author="ISB Admin Panel", email="admin@isbdomesticstaff.pk"):
        self.root = str(root)
        self.remote = remote_url
        self.branch = branch
        self.enabled = enabled and bool(remote_url)
        self.author, self.email = author, email
        self.env = dict(os.environ)
        if ssh_key:
            kh = known_hosts or os.path.join(os.path.dirname(ssh_key), "known_hosts")
            self.env["GIT_SSH_COMMAND"] = (
                f"ssh -i {ssh_key} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new "
                f"-o UserKnownHostsFile={kh} -o BatchMode=yes"
            )
        self.env["GIT_TERMINAL_PROMPT"] = "0"
        self.lock_path = os.path.join(self.root, ".git", "isb-admin.lock")

    def git(self, *args, check=True, timeout=120):
        r = subprocess.run(["git", "-c", f"user.name={self.author}", "-c", f"user.email={self.email}", *args],
                           cwd=self.root, env=self.env, capture_output=True, text=True, timeout=timeout)
        if check and r.returncode != 0:
            raise GitError((r.stderr or r.stdout).strip()[-800:])
        return r

    @contextmanager
    def _locked(self):
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        with open(self.lock_path, "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def _sync(self):
        """Throw away stray edits in the folder and catch up with GitHub.
        Returns a warning string or None."""
        self.git("reset", "--hard", "HEAD")
        try:
            self.git("fetch", self.remote, self.branch, timeout=90)
        except (GitError, subprocess.TimeoutExpired) as e:
            return f"Could not reach GitHub ({e}). Your change is live but not backed up yet."
        ahead = self.git("rev-list", "--count", "FETCH_HEAD..HEAD").stdout.strip()
        if ahead == "0":
            self.git("reset", "--hard", "FETCH_HEAD")
            return None
        # earlier admin changes that never reached GitHub: replay them on top
        r = self.git("rebase", "-X", "theirs", "FETCH_HEAD", check=False)
        if r.returncode != 0:
            self.git("rebase", "--abort", check=False)
            self.git("reset", "--hard", "FETCH_HEAD")
            return "Some older changes that were never backed up could not be merged and were dropped."
        return None

    def transaction(self, message, apply):
        """Run apply() (which edits files and rebuilds) and publish the result.
        Returns a list of warnings (empty when everything went fine)."""
        if not self.enabled:
            apply()
            return []
        with self._locked():
            warnings = []
            for attempt in range(3):
                w = self._sync()
                try:
                    apply()
                except Exception:
                    self.git("reset", "--hard", "HEAD", check=False)
                    raise
                self.git("add", "-A")
                if self.git("diff", "--cached", "--quiet", check=False).returncode == 0:
                    return warnings + ([w] if w else [])
                self.git("commit", "-q", "-m", message)
                if w and "Could not reach GitHub" in w:
                    return warnings + [w]
                r = self.git("push", self.remote, f"HEAD:refs/heads/{self.branch}", check=False, timeout=120)
                if r.returncode == 0:
                    return warnings + ([w] if w else [])
                err = (r.stderr or r.stdout).strip()
                if "rejected" in err or "fetch first" in err or "non-fast-forward" in err:
                    # someone pushed meanwhile: drop our commit, redo the change on top of theirs
                    self.git("reset", "--hard", "HEAD~1")
                    continue
                return warnings + [f"Saved on the website, but the GitHub backup failed: {err[-300:]}"]
            return warnings + ["Saved on the website, but GitHub kept changing; the backup will be retried with your next change."]

    def status(self):
        if not self.enabled:
            return {"enabled": False}
        last = self.git("log", "-1", "--format=%h|%s|%cr", check=False).stdout.strip().split("|")
        return {"enabled": True, "commit": last[0] if last else "", "subject": last[1] if len(last) > 1 else "",
                "when": last[2] if len(last) > 2 else ""}
