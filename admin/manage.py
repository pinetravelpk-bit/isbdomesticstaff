#!/usr/bin/env python3
"""Small helper for the admin panel config.

  python3 admin/manage.py init  --site-root /var/www/isbdomesticstaff --config /var/lib/isb-admin/config.json
  python3 admin/manage.py passwd --config /var/lib/isb-admin/config.json
"""
import argparse
import getpass
import json
import os
import secrets
import sys

from werkzeug.security import generate_password_hash


def write(path, cfg):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def ask_login(cfg, username=None):
    user = username or input(f"Admin username [{cfg.get('username') or 'admin'}]: ").strip() or cfg.get("username") or "admin"
    pw = os.environ.get("ISB_ADMIN_PASSWORD")
    while not pw:
        a = getpass.getpass("Admin password (min 8 characters): ")
        b = getpass.getpass("Type it again: ")
        if a != b:
            print("Passwords do not match, try again.")
        elif len(a) < 8:
            print("Too short, use at least 8 characters.")
        else:
            pw = a
    cfg["username"] = user
    cfg["password_hash"] = generate_password_hash(pw, method="pbkdf2:sha256:600000")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["init", "passwd"])
    p.add_argument("--config", default="/var/lib/isb-admin/config.json")
    p.add_argument("--site-root", default="/var/www/isbdomesticstaff")
    p.add_argument("--remote", default="git@github.com:pinetravelpk-bit/isbdomesticstaff.git")
    p.add_argument("--ssh-key", default="")
    p.add_argument("--username")
    p.add_argument("--site-url", default="https://isbdomesticstaff.pk/")
    p.add_argument("--no-git", action="store_true")
    p.add_argument("--insecure-cookies", action="store_true", help="for local testing over plain http")
    a = p.parse_args()

    cfg = {}
    if os.path.exists(a.config):
        with open(a.config, encoding="utf-8") as f:
            cfg = json.load(f)

    if a.command == "init":
        cfg.setdefault("secret_key", secrets.token_hex(32))
        cfg["site_root"] = a.site_root
        cfg["site_url"] = a.site_url
        cfg["secure_cookies"] = not a.insecure_cookies
        cfg["git"] = {"enabled": not a.no_git, "remote": a.remote, "branch": "main",
                      "ssh_key": a.ssh_key or os.path.join(os.path.dirname(a.config), "deploy_key")}
        if not cfg.get("password_hash"):
            ask_login(cfg, a.username)
        write(a.config, cfg)
        print(f"Saved {a.config}")
    else:
        if not cfg:
            sys.exit("No config yet, run init first.")
        ask_login(cfg, a.username)
        write(a.config, cfg)
        print("Login updated.")


if __name__ == "__main__":
    main()
