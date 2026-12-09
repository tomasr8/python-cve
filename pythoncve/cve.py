import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from pythoncve.models import Severity, Tag
from pythoncve.util import parse_cpython_version


API_URL = "https://cve.circl.lu/api/cve/"

# The API allows 20 requests/minute per IP for anonymous clients. On 429 the
# retry sleeps for the duration given in Retry-After (falling back to
# exponential backoff) instead of failing the whole run.
session = requests.Session()
session.headers["User-Agent"] = "pythoncve (+https://github.com/tomasr8/python-cve)"
session.mount(
    "https://",
    HTTPAdapter(
        max_retries=Retry(total=5, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504])
    ),
)


def fetch_cve_data(
    cve: str,
) -> dict:
    resp = session.get(f"{API_URL}{cve}", timeout=30)
    resp.raise_for_status()
    return resp.json()


def get_affected_versions(cve_data: dict, tags: set[Tag]) -> set[tuple[int, int, int]]:
    """Get the affected CPython versions from the CVE data."""
    affected = cve_data.get("containers", {}).get("cna", {}).get("affected", [{}])[0]
    versions = affected.get("versions", [])
    python_versions = [
        v for v in versions if v.get("versionType") == "python" and v.get("status") == "affected"
    ]
    if not python_versions:
        return set()

    versions = set()
    for v in python_versions:
        assert "version" in v
        assert "lessThan" in v

        version = v["version"]
        if version == "0":
            # Convert to a valid version
            version = "0.0.0"

        version_value = parse_cpython_version(version)
        less_than = parse_cpython_version(v["lessThan"])

        if not version_value or not less_than:
            continue

        versions |= {t.version for t in tags if version_value <= t.version < less_than}

    return versions


def get_severity(cve_data: dict) -> Severity | None:
    """Get the CVSS severity from the CVE data."""
    metrics = cve_data.get("containers", {}).get("cna", {}).get("metrics", {})
    if not metrics:
        return None

    assert len(metrics) == 1
    metric = metrics[0]

    cvss = metric.get("cvssV4_0") or metric.get("cvssV3_1")
    if not cvss:
        return None

    severity_name = cvss.get("baseSeverity")
    severity_score = cvss.get("baseScore")
    version = cvss.get("version")
    assert severity_name is not None
    assert severity_score is not None
    assert version is not None
    if severity_name == "NONE":
        # A 0.0 score (e.g. CVE-2026-3479) is treated the same as no rating
        return None
    return Severity(name=severity_name, score=severity_score, version=version)
