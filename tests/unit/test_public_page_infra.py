"""Hosting of the public page (infra/public_page.tf)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INFRA = ROOT / "infra"


def _tf() -> str:
    return (INFRA / "public_page.tf").read_text()


def _block(kind: str, name: str) -> str:
    return re.search(rf'resource "{kind}" "{name}" \{{(.*?)\n\}}', _tf(), re.S).group(1)


def test_the_bucket_is_private_and_drops_previews() -> None:
    access = _block("aws_s3_bucket_public_access_block", "public_page")
    assert len(re.findall(r"= true", access)) == 4
    lifecycle = _block("aws_s3_bucket_lifecycle_configuration", "public_page")
    assert 'prefix = "_preview/"' in lifecycle and re.search(r"days\s*=\s*1\b", lifecycle)


def test_the_csp_is_enforced_and_is_the_one_the_browser_tests_use() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    import preview_public_page

    headers = _block("aws_cloudfront_response_headers_policy", "public_page")
    csp = re.search(r'join\("; ", \[(.*?)\]\)', headers, re.S).group(1)
    assert "; ".join(re.findall(r'"([^"]+)"', csp)) == preview_public_page.CSP
    assert "content_security_policy {" in headers and "unsafe" not in csp
    assert "Report-Only" not in headers
    assert '"strict-origin-when-cross-origin"' in headers  # YouTube refuses to play without it


def test_the_api_role_reaches_only_this_site() -> None:
    roles = (INFRA / "lambda_roles.tf").read_text()
    role = re.search(r'module "role_curation" \{(.*?)\n\}', roles, re.S).group(1)
    files = re.search(r'sid\s*= "PublicPageFiles"(.*?)\},\n', role, re.S).group(1)
    assert set(re.findall(r'"(s3:\w+)"', files)) == {"s3:PutObject", "s3:DeleteObject"}
    assert '"${aws_s3_bucket.public_page.arn}/*"' in files
    listing = re.search(r'sid\s*= "ListPublicPage"(.*?)\},\n', role, re.S).group(1)
    assert "aws_s3_bucket.public_page.arn]" in listing
    refresh = re.search(r'sid\s*= "RefreshPublicPage"(.*?)\},\n', role, re.S).group(1)
    assert "aws_cloudfront_distribution.public_page.arn]" in refresh


def test_without_a_domain_nothing_needs_dns_or_a_certificate() -> None:
    variables = (INFRA / "variables.tf").read_text()
    domain = re.search(r'variable "public_page_domain" \{(.*?)\n\}', variables, re.S).group(1)
    assert re.search(r'default\s*= ""', domain)
    blocks = re.findall(
        r'(?:resource|data) "aws_(?:acm|route53)\w*" "\w+" \{(.*?)\n\}', _tf(), re.S
    )
    assert len(blocks) >= 4
    for block in blocks:
        assert re.search(r"count\s*=\s*local\.public_page_dns|for_each\s*=", block)
    distribution = _block("aws_cloudfront_distribution", "public_page")
    assert '"TLSv1.2_2021"' in distribution


def test_the_certificate_records_have_keys_known_before_the_certificate_exists() -> None:
    """Keys taken from the certificate fail the plan: "Invalid for_each argument"."""
    records = _block("aws_route53_record", "public_page_validation")
    assert re.search(r"for_each\s*= toset\(local\.public_page_hosts\)", records)


def test_missing_pages_answer_404() -> None:
    distribution = _block("aws_cloudfront_distribution", "public_page")
    assert "for_each = [403, 404]" in distribution  # S3 says 403 when listing isn't allowed
    assert re.search(r"response_code\s*= 404", distribution)
    assert '"/404.html"' in distribution


def test_the_deploy_role_cannot_buy_domains() -> None:
    policy = (INFRA / "bootstrap" / "deploy-role-policy.json").read_text()
    assert "route53domains" not in policy and '"route53:*"' in policy and '"acm:*"' in policy


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_router() -> None:
    def run(host: str, uri: str) -> dict:
        event = {"request": {"uri": uri, "headers": {"host": {"value": host}}}}
        code = (INFRA / "functions" / "public_page_router.js").read_text()
        script = f"{code}\nconsole.log(JSON.stringify(handler({json.dumps(event)})))"
        return json.loads(subprocess.check_output(["node", "-e", script], text=True))

    for uri, target in {
        "/": "/index.html",
        "/3": "/3/index.html",
        "/3/": "/3/index.html",
        "/_preview/a_b-C/3": "/_preview/a_b-C/3/index.html",
        "/assets/page.abc.css": "/assets/page.abc.css",
    }.items():
        assert run("example.com", uri)["uri"] == target
    moved = run("www.example.com", "/3")
    assert moved["statusCode"] == 301
    assert moved["headers"]["location"]["value"] == "https://example.com/3"
