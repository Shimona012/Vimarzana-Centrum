"""Native zero-dependency PyPI/OSV supply-chain vulnerability scanner for Vimarzana Centrum.

Queries https://api.osv.dev/v1/querybatch against packages listed in requirements.txt
(using the installed version where available, or pinned version otherwise).
"""

import importlib.metadata
import json
import os
import re
import sys
import urllib.error
import urllib.request

OSV_QUERYBATCH_URL = "https://api.osv.dev/v1/querybatch"
OSV_VULN_URL = "https://api.osv.dev/v1/vulns/"


def parse_requirements(req_path: str) -> list[dict]:
    """Parse requirements.txt lines into package name, constraint, and installed version."""
    entries = []
    with open(req_path, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            pkg = re.split(r"[=<>!~;\[]", line)[0].strip()
            if not pkg:
                continue
            pinned_match = re.search(r"==([^\s;]+)", line)
            pinned_ver = pinned_match.group(1) if pinned_match else None
            try:
                installed_ver = importlib.metadata.version(pkg)
            except importlib.metadata.PackageNotFoundError:
                installed_ver = None
            entries.append(
                {
                    "package": pkg,
                    "requirement": line,
                    "pinned_version": pinned_ver,
                    "installed_version": installed_ver,
                }
            )
    return entries


def query_osv_batch(queries: list[dict]) -> list[dict]:
    """Query OSV.dev batch endpoint and return results aligned with queries."""
    req = urllib.request.Request(
        OSV_QUERYBATCH_URL,
        data=json.dumps({"queries": queries}).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "Vimarzana-OSV-Audit/1.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return payload.get("results", [])


def fetch_vuln_summary(vuln_id: str) -> dict:
    """Fetch brief summary, aliases, and fixed versions for a single OSV advisory ID."""
    try:
        req = urllib.request.Request(
            f"{OSV_VULN_URL}{vuln_id}",
            headers={"User-Agent": "Vimarzana-OSV-Audit/1.0"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        fixed_versions = []
        for aff in data.get("affected", []):
            for rng in aff.get("ranges", []):
                for ev in rng.get("events", []):
                    if "fixed" in ev:
                        fixed_versions.append(ev["fixed"])
        return {
            "id": vuln_id,
            "summary": data.get("summary") or "(no summary provided)",
            "aliases": data.get("aliases", []),
            "fixed": sorted(set(fixed_versions)),
        }
    except Exception as exc:
        return {"id": vuln_id, "summary": f"lookup failed: {exc}", "aliases": [], "fixed": []}


def main() -> int:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    req_path = os.path.join(base_dir, "requirements.txt")
    if not os.path.isfile(req_path):
        print(f"ERROR: requirements.txt not found at {req_path}", file=sys.stderr)
        return 1

    entries = parse_requirements(req_path)
    queries = []
    meta = []
    uninstalled = []

    for item in entries:
        ver = item["installed_version"] or item["pinned_version"]
        if not ver:
            uninstalled.append(item)
            continue
        queries.append({"package": {"name": item["package"], "ecosystem": "PyPI"}, "version": ver})
        meta.append((item, ver))

    print(f"Vimarzana Centrum Native OSV Supply-Chain Audit (Python {sys.version.split()[0]})")
    print(f"Scanning {len(queries)} packages from {req_path}...\n")

    try:
        results = query_osv_batch(queries)
    except urllib.error.URLError as exc:
        print(f"ERROR: Failed to reach OSV.dev API: {exc}", file=sys.stderr)
        return 2

    vulnerable_count = 0
    for (item, ver), res in zip(meta, results):
        vulns = res.get("vulns", [])
        pkg = item["package"]
        src = "installed" if item["installed_version"] else "pinned"
        if not vulns:
            print(f"[OK]   {pkg:<18} {src}={ver:<12} 0 known vulnerabilities")
            continue

        vulnerable_count += 1
        ids = [v.get("id") for v in vulns if v.get("id")]
        print(f"[WARN] {pkg:<18} {src}={ver:<12} {len(ids)} advisories: {', '.join(ids[:5])}{' ...' if len(ids) > 5 else ''}")
        for vid in ids[:3]:
            info = fetch_vuln_summary(vid)
            aliases = ", ".join(info["aliases"][:3]) if info["aliases"] else "none"
            fixed = ", ".join(info["fixed"][:3]) if info["fixed"] else "none"
            print(f"         - {vid} ({aliases}) | fixed in: {fixed} | {info['summary']}")

    if uninstalled:
        print("\nPackages in requirements.txt not installed locally and unpinned:")
        for item in uninstalled:
            print(f"[SKIP] {item['package']:<18} constraint={item['requirement']}")

    print(f"\nSummary: {len(meta) - vulnerable_count}/{len(meta)} checked packages clean, {vulnerable_count} with advisories.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
