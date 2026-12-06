# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Non-URL credentials in storage log lines and findings (spec 003, FR-065; CWE-532): each credential form a
gitleaks default rule id names, written by `StorageLog.write` and planted in a file name and a state directory,
reaches neither the written bytes nor a finding; a line without one is written whole; and the scan's work is
linear.

Every credential-shaped value here is built at run time from `SECRETMARK` and `X` (or the digits and hex letters a
format needs), so no source line holds one. Each form follows the vendor's public format, at the row's floor; its
near miss is one character short of the floor, or misses the format's marker."""

from __future__ import annotations

import base64
import itertools
import string
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from benchhand_contracts import Finding
from benchhand_core.storage import ProjectLayout, StateOpening, StateUnavailable, privacy, storage_registry
from benchhand_core.storage import credentials as rules
from benchhand_core.storage.logs import StorageLog, create_log
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot
from benchhand_core.storage.privacy import REMOVED, LogMessage
from benchhand_core.storage.state import StateDatabase
from hypothesis import given, settings
from hypothesis import strategies as st

from .conftest import name_of

REDACTED = "[credential " + "removed]"
"""The retired URL rules' placeholder (bhn-gqey.3 phase 4): no surface writes it any more, so it pins absence."""

ALNUM = string.ascii_letters + string.digits
UPPER = string.ascii_uppercase + string.digits
HEX = string.hexdigits
DIGITS = string.digits
WORD = ALNUM + "_-"
B64 = ALNUM + "+/="
V = 12
"""The length of a planted vendor key's value: long enough for any vendor's format; the table has no floor."""
GITLEAKS_RULES = 222
"""How many rules gitleaks' default rule set holds at the version `mise.toml` pins (8.30.1)."""


def fill(chars: str, size: int) -> Filled:
    """`size` characters of `chars`: `SECRETMARK` and `X`, as far as `chars` holds them, else its first one."""
    pool = [char for char in "SECRETMARKX" if char in chars] or [chars[0]]
    return Filled("".join(pool[index % len(pool)] for index in range(size)))


class Filled(str):
    """A planted value, as `fill` makes it."""

    __slots__ = ()


@dataclass(frozen=True)
class Case:
    """A line holding a rule's credential form, what in it must not be written, and a line that holds none."""

    line: str
    planted: tuple[str, ...]
    clean: str


def tok(prefix: str, chars: str, size: int) -> Case:
    """A token in a vendor's format: a prefix and `size` characters; one fewer is no token."""
    return Case(prefix + fill(chars, size), (fill(chars, size),), prefix + fill(chars, size - 1))


def kv(key: str, size: int = V, chars: str = ALNUM, clean: int | None = None) -> Case:
    """A `key = value` pair whose value is `size` characters long; with no separator, it is no secret."""
    value = fill(chars, size)
    return Case(f"{key} = {value}", (value,), f"{key} {fill(chars, size - 1 if clean is None else clean)}")


def parts(*pieces: str, clean: str) -> Case:
    """A token built of literal and filled pieces; no filled piece may be written."""
    return Case("".join(pieces), tuple(piece for piece in pieces if isinstance(piece, Filled)), clean)


def lead(text: str) -> str:
    """The base64 characters `text` fixes at the start of its encoding: how a vendor's base64 token starts."""
    raw = text.encode()
    return base64.b64encode(raw).decode()[: len(raw) * 8 // 6]


def _pem(label: str) -> str:
    return f"{'-' * 5}{label}{'-' * 5}"


_PRIVATE = "PRIVATE" + " KEY"
"""Built from two pieces, so no source line holds a private key's header for a hook to find."""


_BEDROCK = "bedrock-api-key-" + lead("bedrock.amazonaws.com")
_NUGET_KEY = "ClearText" + "Pass" + "word"
"""NuGet's own key name, joined here."""

# Each id of gitleaks' default rule set that a row covers, with one line that holds its form and one that holds
# none, written from the vendor's public format.
CASES: dict[str, Case] = {
    "1password-secret-key": tok("A3-", WORD, 30),
    "1password-service-account-token": tok("ops_", B64, 100),
    "adafruit-api-key": kv("adafruit"),
    "adobe-client-id": kv("adobe"),
    "adobe-client-secret": tok("p8e-", ALNUM, 32),
    "age-secret-key": tok("AGE-SECRET-KEY-1", UPPER, 58),
    "airtable-api-key": kv("airtable"),
    "airtable-personnal-access-token": parts(
        "pat", fill(ALNUM, 14), ".", fill(HEX, 64), clean=f"pat{fill(ALNUM, 14)}-{fill(HEX, 64)}"
    ),
    "algolia-api-key": kv("algolia"),
    "alibaba-access-key-id": tok("LTAI", ALNUM, 12),
    "alibaba-secret-key": kv("aliyun"),
    "anthropic-admin-api-key": tok("sk-ant-admin01-", WORD, 32),
    "anthropic-api-key": tok("sk-ant-api03-", WORD, 34),
    "artifactory-api-key": tok("AKCp", ALNUM, 60),
    "artifactory-reference-token": tok(lead("ref"), ALNUM, 50),
    "asana-client-id": kv("asana", 16, DIGITS, clean=V - 1),
    "asana-client-secret": kv("asana", 32, clean=V - 1),
    "atlassian-api-token": kv("jira"),
    "authress-service-client-access-key": parts(
        "sc_",
        fill(ALNUM, 5),
        ".",
        fill(ALNUM, 4),
        ".acc_",
        fill(ALNUM, 10),
        ".",
        fill(ALNUM, 30),
        clean=f"sc_{fill(ALNUM, 5)}.{fill(ALNUM, 4)}.acx_{fill(ALNUM, 10)}.{fill(ALNUM, 30)}",
    ),
    "aws-access-token": tok("AKIA", UPPER, 16),
    "aws-amazon-bedrock-api-key-long-lived": tok("ABSK", B64, 64),
    "aws-amazon-bedrock-api-key-short-lived": Case(
        _BEDROCK + fill(B64, 20), (_BEDROCK, fill(B64, 20)), f"bedrock-api-key-{fill(B64, 20)}"
    ),
    "azure-ad-client-secret": parts(
        fill(ALNUM, 3), "8Q~", fill(ALNUM, 30), clean=f"{fill(ALNUM, 3)}8Q~{fill(ALNUM, 29)}"
    ),
    "beamer-api-token": kv("beamer"),
    "bitbucket-client-id": kv("bitbucket"),
    "bitbucket-client-secret": kv("bitbucket", 64, clean=V - 1),
    "bittrex-access-key": kv("bittrex"),
    "bittrex-secret-key": kv("bittrex", 32, clean=V - 1),
    "cisco-meraki-api-key": kv("meraki", 40, HEX, clean=V - 1),
    "clickhouse-cloud-api-secret-key": tok("4b1d", ALNUM, 36),
    "clojars-api-token": tok("CLOJARS_", ALNUM, 40),
    "cloudflare-api-key": kv("cloudflare", 40, clean=V - 1),
    "cloudflare-global-api-key": kv("cloudflare", 37, HEX, clean=V - 1),
    "cloudflare-origin-ca-key": parts(
        "v1.0-", fill(HEX, 24), "-", fill(HEX, 64), clean=f"v1.0-{fill(HEX, 24)}-{fill(HEX, 63)}"
    ),
    "codecov-access-token": kv("codecov"),
    "cohere-api-token": kv("cohere"),
    "coinbase-access-token": kv("coinbase"),
    "confluent-access-token": kv("confluent"),
    "confluent-secret-key": kv("confluent", 64, clean=V - 1),
    "contentful-delivery-api-token": kv("contentful"),
    "curl-auth-header": Case(
        f"curl -H 'Authorization: Bearer {fill(ALNUM, 16)}'",
        (fill(ALNUM, 16),),
        "Authorization header missing",
    ),
    "curl-auth-user": Case(f"curl -u tok-EXAMPLE:{fill(ALNUM, 12)}", (fill(ALNUM, 12),), "sort -u names.txt"),
    "databricks-api-token": tok("dapi", HEX, 32),
    "datadog-access-token": kv("datadog"),
    "defined-networking-api-token": tok("dnkey-", WORD, 20),
    "digitalocean-access-token": tok("doo_v1_", HEX, 64),
    "digitalocean-pat": tok("dop_v1_", HEX, 64),
    "digitalocean-refresh-token": tok("dor_v1_", HEX, 64),
    "discord-api-token": kv("discord", 64, HEX, clean=V - 1),
    "discord-client-id": kv("discord", 18, DIGITS, clean=V - 1),
    "discord-client-secret": kv("discord", 32, clean=V - 1),
    "doppler-api-token": tok("dp.pt.", ALNUM, 40),
    "droneci-access-token": kv("droneci"),
    "dropbox-api-token": kv("dropbox"),
    "dropbox-long-lived-api-token": kv("dropbox", 64, clean=V - 1),
    "dropbox-short-lived-api-token": kv("dropbox", 138, clean=V - 1),
    "duffel-api-token": tok("duffel_test_", WORD, 40),
    "dynatrace-api-token": parts(
        "dt0c01.", fill(ALNUM, 24), ".", fill(ALNUM, 64), clean=f"dt0c01.{fill(ALNUM, 24)}.{fill(ALNUM, 63)}"
    ),
    "easypost-api-token": tok("EZAK", ALNUM, 40),
    "easypost-test-api-token": tok("EZTK", ALNUM, 40),
    "etsy-access-token": kv("etsy"),
    "facebook-access-token": parts(
        fill(DIGITS, 15), "|", fill(WORD, 24), clean=f"{fill(DIGITS, 14)}|{fill(WORD, 24)}"
    ),
    "facebook-page-access-token": tok("EAA", ALNUM, 100),
    "facebook-secret": kv("facebook", 32, HEX, clean=V - 1),
    "fastly-api-token": kv("fastly"),
    "finicity-api-token": kv("finicity", 32, HEX, clean=V - 1),
    "finicity-client-secret": kv("finicity", 20, clean=V - 1),
    "finnhub-access-token": kv("finnhub"),
    "flickr-access-token": kv("flickr"),
    "flutterwave-encryption-key": Case(
        f"FLWSECK_TEST{fill(HEX, 12)}", (fill(HEX, 12),), f"FLWSECK_TEST{fill(HEX, 6)}"
    ),
    "flutterwave-public-key": Case(f"FLWPUBK_TEST-{fill(HEX, 32)}-X", (fill(HEX, 32),), "FLWPUBK_TEST"),
    "flutterwave-secret-key": Case(
        f"FLWSECK_TEST-{fill(HEX, 32)}-X", (fill(HEX, 32),), f"FLWSECK_TEST-{fill(HEX, 5)}"
    ),
    "flyio-access-token": tok("fo1_", WORD, 40),
    "frameio-api-token": tok("fio-u-", WORD, 40),
    "freemius-secret-key": Case(
        f'"secret_key" => "sk_{fill(ALNUM, 29)}"',
        (fill(ALNUM, 29),),
        f'"secret_key" sk_{fill(ALNUM, 29)}',
    ),
    "freshbooks-access-token": kv("freshbooks"),
    "gcp-api-key": tok("AIza", WORD, 35),
    "generic-api-key": kv("client_secret", 8),
    "github-app-token": tok("ghu_", ALNUM, 36),
    "github-fine-grained-pat": tok("github_pat_", WORD, 22),
    "github-oauth": tok("gho_", ALNUM, 36),
    "github-pat": tok("ghp_", ALNUM, 36),
    "github-refresh-token": tok("ghr_", ALNUM, 36),
    "gitlab-cicd-job-token": tok("glcbt-", WORD, 20),
    "gitlab-deploy-token": tok("gldt-", WORD, 20),
    "gitlab-feature-flag-client-token": tok("glffct-", WORD, 20),
    "gitlab-feed-token": tok("glft-", WORD, 20),
    "gitlab-incoming-mail-token": tok("glimt-", WORD, 20),
    "gitlab-kubernetes-agent-token": tok("glagent-", WORD, 20),
    "gitlab-oauth-app-secret": tok("gloas-", WORD, 20),
    "gitlab-pat": tok("glpat-", WORD, 20),
    "gitlab-pat-routable": parts(
        "glpat-", fill(WORD, 27), ".", fill(ALNUM, 9), clean=f"glpat-{fill(WORD, 19)}"
    ),
    "gitlab-ptt": tok("glptt-", HEX, 20),
    "gitlab-rrt": tok("GR1348941", WORD, 20),
    "gitlab-runner-authentication-token": tok("glrt-", WORD, 20),
    "gitlab-runner-authentication-token-routable": parts(
        "glrt-t1_", fill(WORD, 27), ".", fill(ALNUM, 9), clean=f"glrt-{fill(WORD, 19)}"
    ),
    "gitlab-scim-token": tok("glsoat-", WORD, 20),
    "gitlab-session-cookie": Case(
        f"_gitlab_session={fill(ALNUM, 20)}", (fill(ALNUM, 20),), f"_gitlab_session {fill(ALNUM, 7)}"
    ),
    "gitter-access-token": kv("gitter"),
    "gocardless-api-token": kv("gocardless"),
    "grafana-api-key": tok(lead('{"k":"'), ALNUM, 40),
    "grafana-cloud-api-token": tok("glc_", ALNUM, 32),
    "grafana-service-account-token": parts(
        "glsa_", fill(ALNUM, 32), "_", fill(HEX, 8), clean=f"glsa_{fill(ALNUM, 32)}_{fill(HEX, 7)}"
    ),
    "harness-api-key": parts(
        "pat.",
        fill(WORD, 22),
        ".",
        fill(ALNUM, 24),
        ".",
        fill(ALNUM, 20),
        clean=f"pat.{fill(WORD, 22)}.{fill(ALNUM, 24)}.{fill(ALNUM, 19)}",
    ),
    "hashicorp-tf-api-token": parts(
        fill(ALNUM, 14), ".atlasv1.", fill(WORD, 40), clean=f"{fill(ALNUM, 13)}.atlasv1.{fill(WORD, 40)}"
    ),
    "hashicorp-tf-password": Case(
        f'admin_passwd = "{fill(ALNUM, 8)}"', (fill(ALNUM, 8),), f'admin_passwd "{fill(ALNUM, 7)}"'
    ),
    "heroku-api-key": kv("heroku", 36, HEX, clean=V - 1),
    "heroku-api-key-v2": tok("HRKU-AA", WORD, 38),
    "hubspot-api-key": kv("hubspot", 36, HEX, clean=V - 1),
    "huggingface-access-token": tok("hf_", ALNUM, 30),
    "huggingface-organization-api-token": tok("api_org_", ALNUM, 30),
    "infracost-api-token": tok("ico-", ALNUM, 32),
    "intercom-api-key": kv("intercom"),
    "intra42-client-secret": tok("s-s4t2ud-", HEX, 64),
    "jfrog-api-key": kv("jfrog", 73, clean=V - 1),
    "jfrog-identity-token": kv("artifactory", 64, clean=V - 1),
    "jwt": parts(
        "ey",
        fill(ALNUM, 10),
        ".ey",
        fill(ALNUM, 10),
        ".",
        fill(ALNUM, 10),
        clean=f"ey{fill(ALNUM, 10)}.ab{fill(ALNUM, 10)}",
    ),
    "jwt-base64": tok(lead("eyJ"), ALNUM, 40),
    "kraken-access-token": Case(
        f"kraken = +{fill(ALNUM, V - 1)}", (fill(ALNUM, V - 1),), f"kraken +{fill(ALNUM, V - 2)}"
    ),
    "kubernetes-secret-yaml": Case(
        f"kind: Secret\ndata:\n  db: {fill(B64, 16)}",
        (fill(B64, 16),),
        f"kind: ConfigMap\ndata:\n  db: {fill(B64, 16)}",
    ),
    "kucoin-access-token": kv("kucoin", 24, HEX, clean=V - 1),
    "kucoin-secret-key": kv("kucoin", 36, HEX, clean=V - 1),
    "launchdarkly-access-token": kv("launch_darkly"),
    "linear-api-key": tok("lin_api_", ALNUM, 32),
    "linear-client-secret": kv("linear", 32, HEX, clean=V - 1),
    "linkedin-client-id": kv("linkedin"),
    "linkedin-client-secret": kv("linked_in", 16, clean=V - 1),
    "lob-api-key": kv("lob"),
    "lob-pub-api-key": kv("lob", 40, clean=V - 1),
    "looker-client-id": kv("looker"),
    "looker-client-secret": kv("looker", 24, clean=V - 1),
    "mailchimp-api-key": kv("mailchimp"),
    "mailgun-private-api-token": kv("mailgun"),
    "mailgun-pub-key": kv("mailgun", 39, clean=V - 1),
    "mailgun-signing-key": kv("mailgun", 50, clean=V - 1),
    "mapbox-api-token": kv("mapbox", 86, clean=V - 1),
    "mattermost-access-token": kv("mattermost"),
    "maxmind-license-key": parts(
        fill(ALNUM, 6), "_", fill(ALNUM, 29), "_mmk", clean=f"{fill(ALNUM, 29)}_mmk"
    ),
    "messagebird-api-token": kv("messagebird"),
    "messagebird-client-id": kv("message_bird", 36, HEX, clean=V - 1),
    "microsoft-teams-webhook": tok("webhook.office.com/webhookb2/", WORD, 36),
    "netlify-access-token": kv("netlify"),
    "new-relic-browser-api-token": kv("newrelic"),
    "new-relic-insert-key": kv("new-relic", 37, clean=V - 1),
    "new-relic-user-api-id": kv("new_relic", 64, clean=V - 1),
    "new-relic-user-api-key": kv("newrelic", 32, clean=V - 1),
    "notion-api-token": tok("ntn_", ALNUM, 40),
    "npm-access-token": tok("npm_", ALNUM, 36),
    "nuget-config-password": Case(
        f'<add key="{_NUGET_KEY}" value="{fill(ALNUM, 8)}">',
        (fill(ALNUM, 8),),
        f'<add name="User" value="{"X" * 8}">',
    ),
    "nytimes-access-token": kv("nytimes"),
    "octopus-deploy-api-key": tok("API-", UPPER, 20),
    "okta-access-token": kv("okta"),
    "openai-api-key": parts(
        "sk-proj-",
        fill(ALNUM, 16),
        lead("OpenAI"),
        fill(ALNUM, 16),
        clean=f"sk-proj-{fill(ALNUM, 16)}{lead('OpenAI')}{fill(ALNUM, 15)}",
    ),
    "openshift-user-token": tok("sha256~", WORD, 40),
    "perplexity-api-key": tok("pplx-", ALNUM, 40),
    "plaid-api-token": kv("plaid", 60, clean=V - 1),
    "plaid-client-id": kv("plaid", 24, clean=V - 1),
    "plaid-secret-key": kv("plaid", 30, clean=V - 1),
    "planetscale-api-token": tok("pscale_tkn_", WORD, 30),
    "planetscale-oauth-token": tok("pscale_oauth_", WORD, 30),
    "planetscale-password": tok("pscale_pw_", WORD, 30),
    "postman-api-token": parts(
        "PMAK-", fill(HEX, 24), "-", fill(HEX, 34), clean=f"PMAK-{fill(HEX, 24)}-{fill(HEX, 33)}"
    ),
    "prefect-api-token": tok("pnu_", ALNUM, 36),
    "private-key": Case(
        f"{_pem(f'BEGIN RSA {_PRIVATE}')}{fill(B64, 64)}{_pem(f'END RSA {_PRIVATE}')}",
        (fill(B64, 64),),
        f"{_pem('BEGIN PUBLIC KEY')}{fill(B64, 64)}{_pem('END PUBLIC KEY')}",
    ),
    # `private` names a secret too, so the near miss is short of that floor as well.
    "privateai-api-token": kv("private_ai", clean=7),
    "pulumi-api-token": tok("pul-", HEX, 40),
    "pypi-upload-token": tok("pypi-Ag", WORD, 60),
    # `api` names a secret too, so the near miss is short of that floor as well.
    "rapidapi-access-token": kv("rapidapi", 50, clean=7),
    "readme-api-token": tok("rdme_", ALNUM, 40),
    "rubygems-api-token": tok("rubygems_", HEX, 48),
    "scalingo-api-token": tok("tk-us-", WORD, 40),
    "sendbird-access-id": kv("sendbird", 36, HEX, clean=V - 1),
    "sendbird-access-token": kv("sendbird", 40, HEX, clean=V - 1),
    "sendgrid-api-token": tok("SG.", WORD, 50),
    "sendinblue-api-token": parts(
        "xkeysib-", fill(HEX, 64), "-", fill(ALNUM, 16), clean=f"xkeysib-{fill(HEX, 63)}"
    ),
    "sentry-access-token": kv("sentry", 64, HEX, clean=V - 1),
    "sentry-org-token": tok("sntrys_", B64, 40),
    "sentry-user-token": tok("sntryu_", HEX, 40),
    "settlemint-application-access-token": tok("sm_aat_", ALNUM, 16),
    "settlemint-personal-access-token": tok("sm_pat_", ALNUM, 16),
    "settlemint-service-access-token": tok("sm_sat_", ALNUM, 16),
    "shippo-api-token": tok("shippo_live_", HEX, 40),
    "shopify-access-token": tok("shpat_", HEX, 32),
    "shopify-custom-access-token": tok("shpca_", HEX, 32),
    "shopify-private-app-access-token": tok("shppa_", HEX, 32),
    "shopify-shared-secret": tok("shpss_", HEX, 32),
    "sidekiq-secret": parts(
        "BUNDLE_GEMS__CONTRIBSYS__COM: ",
        fill(HEX, 8),
        ":",
        fill(HEX, 8),
        clean=f"BUNDLE_GEMS__CONTRIBSYS__COM {fill(HEX, 7)}",
    ),
    "sidekiq-sensitive-url": parts(
        fill(HEX, 8), ":", fill(HEX, 8), "@gems.contribsys.com", clean=f"{fill(HEX, 17)} gems.contribsys.com"
    ),
    "slack-app-token": tok("xapp-", WORD, 7),
    "slack-bot-token": parts(
        "xoxb-", fill(DIGITS, 10), "-", fill(DIGITS, 10), fill(ALNUM, 4), clean=f"xoxb-{fill(WORD, 6)}"
    ),
    "slack-config-access-token": Case(
        f"xoxe.xoxb-{fill(WORD, 165)}", (fill(WORD, 165),), f"xoxe.{fill(WORD, 6)}"
    ),
    "slack-config-refresh-token": Case(
        f"xoxe-{fill(WORD, 148)}", (fill(WORD, 148),), f"xoxe-{fill(WORD, 6)}"
    ),
    "slack-legacy-bot-token": Case(f"xoxb-{fill(WORD, 27)}", (fill(WORD, 27),), f"xoxb-{fill(WORD, 6)}"),
    "slack-legacy-token": tok("xoxs-", WORD, 7),
    "slack-legacy-workspace-token": tok("xoxa-", WORD, 7),
    "slack-user-token": tok("xoxp-", WORD, 7),
    "slack-webhook-url": tok("hooks.slack.com/services/", B64, 20),
    "snyk-api-token": kv("snyk", 36, HEX, clean=V - 1),
    "sonar-api-token": kv("sonar"),
    "sourcegraph-access-token": tok("sgp_", WORD, 40),
    "square-access-token": tok("sq0atp-", WORD, 22),
    "squarespace-access-token": kv("squarespace", 36, HEX, clean=V - 1),
    "stripe-access-token": tok("sk_live_", ALNUM, 10),
    "sumologic-access-id": kv("sumo", 14, clean=V - 1),
    "sumologic-access-token": kv("sumo", 64, clean=V - 1),
    "telegram-bot-api-token": parts(
        "telegram = ",
        fill(DIGITS, 9),
        ":",
        fill(ALNUM, 35),
        clean=f"telegram {fill(DIGITS, 5)}",
    ),
    "travisci-access-token": kv("travis"),
    "twilio-api-key": tok("SK", HEX, 32),
    "twitch-api-token": kv("twitch"),
    "twitter-access-secret": kv("twitter", 45, clean=V - 1),
    "twitter-access-token": kv("twitter", 36, clean=V - 1),
    "twitter-api-key": kv("twitter"),
    "twitter-api-secret": kv("twitter", 50, clean=V - 1),
    "twitter-bearer-token": parts(
        "twitter = ", fill(ALNUM, 10), "%2B", fill(ALNUM, 10), clean=f"twitter {fill(ALNUM, V - 1)}"
    ),
    "typeform-api-token": kv("typeform"),
    "vault-batch-token": tok("hvb.", WORD, 24),
    "vault-service-token": tok("hvs.", WORD, 24),
    "yandex-access-token": kv("yandex", 92, clean=V - 1),
    "yandex-api-key": kv("yandex"),
    "yandex-aws-access-token": kv("yandex", 40, clean=V - 1),
    "zendesk-secret-key": kv("zendesk"),
}

# More forms of rules with more than one: each must be written without its credential too.
FORMS: dict[str, Case] = {
    "atlassian-prefix": tok("ATATT", WORD, 60),
    "aws-temporary": tok("ASIA", UPPER, 16),
    "aws-a3t": tok("A3T", UPPER, 16),
    "facebook-percent-encoded": parts(
        fill(DIGITS, 15), "%7C", fill(WORD, 24), clean=f"{fill(DIGITS, 14)}%7C{fill(WORD, 24)}"
    ),
    "bintray": kv("bintray"),
    "flyio-machine": tok("fm2_", B64, 40),
    "netlify-prefix": tok("nfp_", ALNUM, 36),
    "notion-legacy": tok("secret_", ALNUM, 40),
    "square-eaaa": tok("EAAA", WORD, 22),
    "stripe-restricted": tok("rk_test_", ALNUM, 10),
    "vault-legacy": tok("s.", ALNUM, 24),
    "sourcegraph-mentioned": Case(
        f"sourcegraph returned {fill(HEX, 40)}", (fill(HEX, 40),), f"sourcegraph returned {fill(HEX, 39)}"
    ),
    "authorization-basic": Case(
        f"Authorization: Basic {fill(B64, 12)}", (fill(B64, 12),), "Authorization Basic"
    ),
    "authorization-no-scheme": Case(
        f"Authorization: {fill(ALNUM, 12)}", (fill(ALNUM, 12),), "Authorization pending"
    ),
    "authorization-other-scheme": Case(
        f"Authorization: Digest {fill(ALNUM, 12)}", (fill(ALNUM, 12),), "Authorization header missing"
    ),
    "authorization-wide-gap": Case(
        f"Authorization: Bearer{' ' * 8}{fill(ALNUM, 4)}", (fill(ALNUM, 4),), "Authorization Bearer"
    ),
    "api-key-header": Case(f"X-Api-Key: {fill(ALNUM, 8)}", (fill(ALNUM, 8),), f"X-Api-Key {fill(ALNUM, 7)}"),
    "make-assign": Case(f"API_TOKEN := {fill(ALNUM, 8)}", (fill(ALNUM, 8),), f"API_TOKEN {fill(ALNUM, 7)}"),
    "xml-element": Case(
        f"<client_secret>{fill(ALNUM, 8)}</client_secret>",
        (fill(ALNUM, 8),),
        "<client_secret/>",
    ),
    "bearer": Case(f"sent bearer {fill(ALNUM, 8)}", (fill(ALNUM, 8),), f"sent bearers {fill(ALNUM, 7)}"),
    "comparison": Case(f'if api_key == "{fill(ALNUM, 8)}":', (fill(ALNUM, 8),), "if api_key is None"),
    "curl-user-quoted": Case(
        f'curl --user "tok-EXAMPLE:{fill(ALNUM, 6)} {fill(ALNUM, 6)}"',
        (fill(ALNUM, 6),),
        "curl --user tok-EXAMPLE",
    ),
    "private-key-no-footer": Case(
        f"{_pem(f'BEGIN OPENSSH {_PRIVATE}')}{fill(B64, 20)}",
        (fill(B64, 20),),
        _pem("BEGIN OPENSSH PUBLIC KEY"),
    ),
    "private-key-encrypted": Case(
        f"{_pem(f'BEGIN ENCRYPTED {_PRIVATE}')}\n{fill(B64, 20)}\n{_pem(f'END ENCRYPTED {_PRIVATE}')}",
        (fill(B64, 20),),
        f"{_pem('BEGIN CERTIFICATE')}\n{fill(B64, 20)}\n{_pem('END CERTIFICATE')}",
    ),
    "private-key-cut-header": Case(
        f"{'-' * 5}BEGIN EC {_PRIVATE} {fill(B64, 20)}",
        (fill(B64, 20),),
        f"{'-' * 5}BEGIN EC PARAMETERS {fill(B64, 20)}",
    ),
    "private-key-pgp": Case(
        f"{_pem(f'BEGIN PGP {_PRIVATE} BLOCK')}{fill(B64, 20)}{_pem(f'END PGP {_PRIVATE} BLOCK')}",
        (fill(B64, 20),),
        f"{_pem('BEGIN PGP PUBLIC KEY BLOCK')}{fill(B64, 20)}{_pem('END PGP PUBLIC KEY BLOCK')}",
    ),
    "kubernetes-string-data": Case(
        f"kind: Secret\nstringData:\n  db: {fill(ALNUM, 16)}",
        (fill(ALNUM, 16),),
        f"kind: ConfigMap\nstringData:\n  db: {fill(ALNUM, 16)}",
    ),
}

ALL = {**CASES, **FORMS}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    return folder.resolve()


@pytest.fixture
def project(home: Path) -> Path:
    root = home / "project"
    root.mkdir()
    return root


@pytest.fixture
def anchor(project: Path) -> Iterator[ProjectAnchor]:
    with ProjectAnchor.open(ProjectLayout(project)) as opened:
        yield opened


_MSG = LogMessage.log_opened
"""The fixed message each log case writes; its one name field is `line` (no free text, bhn-gqey.3 phase 4)."""
_PREFIX = f"{_MSG.value.id}\tpath="
_GONE = f"{REMOVED}\tremoved=1"
"""A line whose one free-text field was removed, as `_read` gives it."""


def _read(path: Path) -> str:
    """A log file's text with each line's fixed message and `path=` field name taken off."""
    lines = path.read_text().splitlines(keepends=True)
    assert all(line.startswith(_PREFIX) for line in lines), lines
    return "".join(line[len(_PREFIX) :] for line in lines)


def _written(anchor: ProjectAnchor, project: Path, home: Path, *lines: str) -> str:
    """The text `StorageLog.write` writes for `lines`, read back."""
    log = create_log(anchor, "storage.log")
    assert isinstance(log, StorageLog), log
    with log:
        for line in lines:
            log.write(_MSG, path=name_of(line))
    return _read(project / ".benchhand" / "logs" / "storage.log")


def _leaks(case: Case, text: str) -> list[str]:
    return [planted for planted in (*case.planted, "SECRETMARK") if planted in text]


# Coverage of gitleaks' default rule set.


def test_every_gitleaks_default_rule_is_covered_by_a_row_or_named_with_its_reason() -> None:
    covered = {rule_id for rule in rules.RULES for rule_id in rule.ids}
    assert covered == set(CASES)
    assert not covered & set(rules.NOT_COVERED)
    assert len(CASES) + len(rules.NOT_COVERED) == GITLEAKS_RULES


@pytest.mark.parametrize("rule_id", sorted(CASES))
def test_each_rule_finds_its_form_and_not_a_near_miss(rule_id: str) -> None:
    """A row that names the id finds its form; no row finds the near miss."""
    case = CASES[rule_id]
    assert any(rule_id in match.ids for match in rules.find(case.line).matches), case.line
    assert rules.find(case.clean).matches == (), case.clean


@pytest.mark.parametrize("case_id", sorted(FORMS))
def test_each_further_form_is_found_and_its_near_miss_is_not(case_id: str) -> None:
    case = FORMS[case_id]
    assert rules.find(case.line).matches, case.line
    assert rules.find(case.clean).matches == (), case.clean


# The log writer (acceptance 2, 3, 5).


@pytest.mark.parametrize("case_id", sorted(ALL))
def test_a_log_line_keeps_no_credential_and_a_clean_line_is_written_whole(
    case_id: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    case = ALL[case_id]
    written = _written(anchor, project, home, f"before {case.line}", case.clean)
    first, second, end = written.split("\n")
    assert _leaks(case, first) == []
    assert first == _GONE
    # A clean line is shown by the name rules; read as words (F2's blank-joined view) it may still name a secret
    # label, `<client_secret/>` among them, and then the whole field is removed: stricter wins.
    worded = rules.verdict(case.clean.replace("/", " ")).hit
    assert second == (_GONE if worded else _name_shown(case.clean)) and end == ""


def _name_shown(line: str) -> str:
    """`line` as a name field shows it when no row hits it: one `[removed]` when its parts, as a whole, are no
    project-relative words (bhn-gqey.11, Q4); else each component by the shape rule alone."""
    parts = line.split("/")
    if len(parts) > 64 or any(map(privacy._is_refused_word, parts)):
        return f"{REMOVED}\tremoved=1"
    shown = "/".join(privacy.shown_component(part) for part in parts)
    count = shown.split("/").count(REMOVED)
    return shown + (f"\tremoved={count}" if count else "")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param(f"https://example.invalid/ghp_{fill(ALNUM, 36)}", REDACTED, id="in-a-url-path"),
        pytest.param(
            f"https://example.invalid/p?q=ghp_{fill(ALNUM, 36)}",
            "https://example.invalid/p",
            id="in-a-dropped-query",
        ),
        pytest.param(
            f"https://AKIA{fill(UPPER, 16)}.example.invalid/p", REDACTED, id="in-a-host-the-url-lowers"
        ),
        pytest.param(
            f"client_secret={fill(ALNUM, 12)}@example.invalid",
            f"{REDACTED}@{REDACTED}",
            id="before-an-at",
        ),
        pytest.param(
            f"ghp_{fill(ALNUM, 36)} https://example.invalid/p",
            f"{REDACTED} https://example.invalid/p",
            id="beside-a-url",
        ),
        pytest.param(
            f"https://someone:tok-EXAMPLE@example.invalid/p token: {fill(ALNUM, 12)}",
            f"https://example.invalid/p token: {REDACTED}",
            id="with-url-userinfo",
        ),
    ],
)
def test_a_credential_anywhere_in_a_line_removes_the_whole_field(line: str, expected: str) -> None:
    """Whole-field removal (bhn-gqey.3): a credential where a URL would show it, in a host the URL would lower-case,
    or one the URL rules drop anyway, is a hit, so the field is `[removed]` whole; `expected` is what the retired
    URL rules alone would have shown. A name field, the one place such a line can now go, is removed whole."""
    assert rules.verdict(line).hit, expected
    shown = privacy.shown_line(_MSG, {"path": name_of(line)})
    assert shown == f"{_MSG.value.id}\tpath={REMOVED}\tremoved=1"
    assert "SECRETMARK" not in shown


# The finding boundary (acceptance 4, 5).


def _name_holds(line: str) -> bool:
    """Whether a file name or folder path can hold `line`: each part non-empty, no `.` or `..`, and at most 255
    bytes. A longer token can't be one name; spread over several, it is no longer the token."""
    found = line.split("/")
    return (
        all(part not in ("", ".", "..") and len(part.encode()) <= 255 for part in found) and "\0" not in line
    )


NAMED = sorted(case_id for case_id, case in ALL.items() if _name_holds(case.line))


def _assert_shows_none(case: Case, finding: Finding, shown: str | None) -> None:
    """The finding holds no planted value; what it shows of the name, if anything, is removed."""
    assert shown is None or REMOVED in shown, finding
    assert _leaks(case, repr(finding)) == []
    assert _leaks(case, finding.model_dump_json()) == []


@pytest.mark.parametrize("case_id", NAMED)
def test_a_credential_in_a_file_name_reaches_no_refusal_finding(
    case_id: str, anchor: ProjectAnchor, project: Path
) -> None:
    case = ALL[case_id]
    finding = _path_finding(anchor, project, case.line)
    assert finding.path is not None, finding  # named, and redacted rather than left out
    _assert_shows_none(case, finding, finding.path)


def _path_finding(anchor: ProjectAnchor, project: Path, name: str) -> Finding:
    """The finding that refuses `name` below `logs/`, planted as a link out of the project."""
    link = project / ".benchhand" / "logs" / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(project / "elsewhere")
    root = anchor.root(RootName.logs)
    assert isinstance(root, SafeRoot), root
    with root:
        refused = root.open_file(name)
    assert isinstance(refused, PathRefusal), refused
    return refused.finding


def _state_finding(project: Path, home: Path, name: str) -> Finding:
    """The finding a state directory at `name` below the home folder gives, when it names another project."""
    state_dir = home / name
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    layout.state_project_file(state_dir).write_text(f"{project.parent}/someone-else\n")
    opening: StateOpening = storage_registry().open(ProjectLayout(project), state_dir)
    if isinstance(opening.state, StateDatabase):
        opening.state.close()
    assert isinstance(opening.state, StateUnavailable), opening
    (finding,) = opening.findings
    assert finding.code == "state.foreign_project"
    return finding


@pytest.mark.parametrize("case_id", NAMED)
def test_a_credential_in_a_state_directory_reaches_no_host_path(
    case_id: str, project: Path, home: Path
) -> None:
    case = ALL[case_id]
    finding = _state_finding(project, home, case.line)
    _assert_shows_none(case, finding, finding.host_path)


# Review r1 (round 3): whole assignment values, a folded key name, Digest parameters, a bearer token of any length,
# an AWS id inside a word, a bare Telegram token and its Bot API path. Each value is built of `SECRETMARK` and `X`
# pieces, and no six-character piece of one may be shown.

_SECRET_PIECE = fill(ALNUM, 10)
_X_PIECE = "X" * 6
_PHRASE = f"{_SECRET_PIECE} {_X_PIECE}! #{_X_PIECE}, {_X_PIECE}"
"""A value with spaces and punctuation in it."""
_VALUE = fill(ALNUM, 12)
_BOT_ID = fill(DIGITS, 9)
_BOT_SECRET = fill(WORD, 35)
_NONCE, _RESPONSE, _CNONCE = fill(ALNUM, 16), fill(ALNUM, 32), fill(ALNUM, 14)


def planted(line: str, *values: str) -> Case:
    """A line whose `values` may not be shown; these cases have no near miss of their own."""
    return Case(line, values, "")


def _whole(line: str) -> Case:
    return planted(line, _SECRET_PIECE, _X_PIECE)


WHOLE: dict[str, Case] = {
    # Finding 1: the whole value, whatever blanks come before it and whatever it holds.
    "six-blanks-after-equals": planted(f"client_secret ={' ' * 6}{_VALUE}", _VALUE),
    "tabs-after-colon": planted(f"api_key:{chr(9) * 9}{_VALUE}", _VALUE),
    "blanks-before-the-operator": planted(f"auth_token{' ' * 40}= {_VALUE}", _VALUE),
    "make-assign-wide-gap": planted(f"API_TOKEN :={' ' * 7}{_VALUE}", _VALUE),
    "blanks-around-a-quoted-key": _whole(f'"api_key"{" " * 8}:{" " * 8}"{_PHRASE}"'),
    "blanks-before-a-call-argument": planted(f'setenv("API_TOKEN",{" " * 8}{_VALUE})', _VALUE),
    "double-quoted-phrase": _whole(f'api_key = "{_PHRASE}"'),
    "single-quoted-punctuation": _whole(f"token: '{_SECRET_PIECE}!;,&{_X_PIECE}'"),
    "backtick-quoted-phrase": _whole(f"secret_value=`{_PHRASE}`"),
    "arrow-quoted-phrase": _whole(f"'secret' =>{' ' * 6}'{_PHRASE}'"),
    "escaped-double-quote": _whole(f'{{"auth_token": "{_SECRET_PIECE}\\" {_X_PIECE}"}}'),
    "escaped-single-quote": _whole(f"token = '{_SECRET_PIECE}\\' {_X_PIECE}'"),
    "unquoted-phrase": _whole(f"client_secret: {_PHRASE}"),
    "unquoted-punctuation": _whole(f"api_key={_SECRET_PIECE}!{_X_PIECE}#X"),
    "punctuation-first": _whole(f"token=!{_SECRET_PIECE}{_X_PIECE}"),
    "plus-equals-phrase": _whole(f"token += {_PHRASE}"),
    "yaml-block-scalar": _whole(f"client_secret: |-\n  {_PHRASE}\n  {_X_PIECE}"),
    # Finding 1: a key name with a lookalike, a compatibility form, an accent or an invisible character in it.
    "cyrillic-letter-in-the-needle": planted(f"t\u043eken = {_VALUE}", _VALUE),
    "cyrillic-letter-after-the-needle": planted(f"secret_v\u0430lue = {_VALUE}", _VALUE),
    "greek-capital-in-the-needle": planted(f"\u0391PI = {_VALUE}", _VALUE),
    "fullwidth-letter": planted(f"\uff53ecret = {_VALUE}", _VALUE),
    "precomposed-accent": planted(f"s\u00e9cret = {_VALUE}", _VALUE),
    "combining-accent": planted(f"se\u0301cret = {_VALUE}", _VALUE),
    "zero-width-space": planted(f"tok\u200ben: {_VALUE}", _VALUE),
    # Finding 2: an `Authorization` header's whole credential, and a bearer token of any length.
    "digest-parameters": planted(
        f'Authorization: Digest username="tok-EXAMPLE", realm="example.invalid", nonce="{_NONCE}", uri="/",'
        f' response="{_RESPONSE}", cnonce="{_CNONCE}", qop=auth, nc=00000001',
        _NONCE,
        _RESPONSE,
        _CNONCE,
    ),
    "proxy-digest": planted(
        f'Proxy-Authorization: Digest username="tok-EXAMPLE", response="{_RESPONSE}", nonce={_NONCE}',
        _RESPONSE,
        _NONCE,
    ),
    "digest-in-json": planted(
        f'{{"Authorization": "Digest username=\\"tok-EXAMPLE\\", response=\\"{_RESPONSE}\\",'
        f' cnonce=\\"{_CNONCE}\\""}}',
        _RESPONSE,
        _CNONCE,
    ),
    "short-bearer": planted(f"Bearer {fill(ALNUM, 6)}", fill(ALNUM, 6)),
    "short-bearer-in-prose": planted(f"sent bearer {fill(ALNUM, 3)}", fill(ALNUM, 3)),
    # Finding 3: an AWS access key id inside a word, and Telegram's bare token and Bot API path.
    "aws-after-an-underscore": planted(f"id_AKIA{fill(UPPER, 16)}", fill(UPPER, 16)),
    "aws-after-a-digit": planted(f"9ASIA{fill(UPPER, 16)}", fill(UPPER, 16)),
    "aws-after-a-letter": planted(f"xAKIA{fill(UPPER, 16)}", fill(UPPER, 16)),
    "telegram-bare": planted(f"{_BOT_ID}:{_BOT_SECRET}", _BOT_ID, _BOT_SECRET),
    "telegram-bot-api-url": planted(
        f"https://api.example.invalid/bot{_BOT_ID}:{_BOT_SECRET}/getMe", _BOT_ID, _BOT_SECRET
    ),
    "telegram-bot-api-path": planted(
        f"api.example.invalid/bot{_BOT_ID}:{_BOT_SECRET}/getMe", _BOT_ID, _BOT_SECRET
    ),
    "telegram-bot-api-encoded": planted(
        f"https://api.example.invalid/bot{_BOT_ID}%3A{_BOT_SECRET}/getMe", _BOT_ID, _BOT_SECRET
    ),
}

WHOLE_NAMED = sorted(case_id for case_id, case in WHOLE.items() if _name_holds(case.line))


def _pieces(case: Case) -> list[str]:
    """Each six-character piece of each planted value, or the whole value when it is shorter."""
    return sorted({value[at : at + 6] for value in case.planted for at in range(max(1, len(value) - 5))})


def _shown_pieces(case: Case, *texts: str) -> list[str]:
    return [piece for piece in _pieces(case) for text in texts if piece in text]


@pytest.mark.parametrize("case_id", sorted(WHOLE))
def test_a_log_line_shows_no_piece_of_a_whole_value(
    case_id: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    case = WHOLE[case_id]
    first, end = _written(anchor, project, home, f"before {case.line}").split("\n")
    assert _shown_pieces(case, first) == [], first
    assert first == _GONE and end == ""


@pytest.mark.parametrize("case_id", WHOLE_NAMED)
def test_a_file_name_finding_shows_no_piece_of_a_whole_value(
    case_id: str, anchor: ProjectAnchor, project: Path
) -> None:
    case = WHOLE[case_id]
    finding = _path_finding(anchor, project, case.line)
    assert finding.path is not None and REMOVED in finding.path, finding
    assert _shown_pieces(case, finding.path, repr(finding), finding.model_dump_json()) == []


@pytest.mark.parametrize("case_id", WHOLE_NAMED)
def test_a_state_directory_finding_shows_no_piece_of_a_whole_value(
    case_id: str, project: Path, home: Path
) -> None:
    case = WHOLE[case_id]
    finding = _state_finding(project, home, case.line)
    assert finding.host_path is None or REMOVED in finding.host_path, finding
    assert _shown_pieces(case, str(finding.host_path), repr(finding), finding.model_dump_json()) == []


HEADERS = ("digest-parameters", "proxy-digest", "digest-in-json", "short-bearer", "short-bearer-in-prose")
"""The finding-2 cases, which the header rows alone must remove: the key rows find an `Authorization` value too."""


@pytest.mark.parametrize("case_id", HEADERS)
def test_the_header_rows_alone_remove_the_whole_credential(case_id: str) -> None:
    # Presence only (item 7): the header rows alone recognise the credential; no offset is cut out of the line.
    case = WHOLE[case_id]
    headers = tuple(rule for rule in rules.RULES if isinstance(rule, rules.Authorization | rules.Token))
    assert rules.verdict(case.line, headers).hit, case_id
    assert not rules.verdict(case.clean, headers).hit, case_id


# Review r1 finding 5: a secret word inside an ordinary word names no secret, so its value is shown whole.

INTACT = {
    "key-inside-a-word": "monkey=assembly-bracket.step",
    "api-inside-a-word": "capital=assembly-bracket.step",
    "vendor-inside-a-word": "global: assembly-bracket.step",
    # Review r2 medium 8 and round-4 rule 5: a vendor's name or a secret word inside an ordinary word, as a file
    # name, a key and a phrase, names no secret.
    "vendor-lob-in-lobster": "lobster=assembly-bracket.step",
    "vendor-lob-in-a-file-name": "lobster-notes.txt",
    "key-in-donkey": "donkey: assembly bracket",
    "key-in-turkey": "turkey = assembly",
    "key-in-keyboard": "keyboard: assembly-bracket.step",
    "token-in-tokenizer": "tokenizer=assembly-bracket.step",
    "auth-in-authority": "authority: assembly bracket",
    "secret-in-secretary": "secretary = assembly",
    "vendor-in-a-camel-word": "myLobster: assembly",
    # Round 4 audit: an option or a subscript named by an ordinary word names no secret.
    "option-named-by-an-ordinary-word": "tool --keyboard river --monkey stone",
    "subscript-of-an-ordinary-word": "monkey[0] = river",
}


@pytest.mark.parametrize("case_id", sorted(INTACT))
def test_a_secret_word_inside_an_ordinary_word_keeps_its_value(
    case_id: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    line = INTACT[case_id]
    assert not rules.verdict(line).hit
    assert _written(anchor, project, home, line) == f"{_name_shown(line)}\n"
    # A finding shows a name by its shape: as itself when it is in it, else `[removed]`; never because of a row.
    shown = line if privacy.shown_component(line) == line else REMOVED
    path = _path_finding(anchor, project, line).path
    assert path is not None and path.endswith(f"/{shown}") and REDACTED not in path
    host_path = _state_finding(project, home, line).host_path
    assert host_path is not None and host_path.startswith(f"~/{shown}/") and REDACTED not in host_path


# Round 4: the one invariant. Review r2 (gpt-6.2-sol at 9fe1eb7f) found six recipes that showed a labelled value
# and two mediums; each case below is planted from `SECRETMARK` and `X` pieces, and no six-character piece of a
# planted value may be shown on any surface.

_LOGIN_WORD = "pass" + "word"
"""The common name of a login secret, joined at run time."""
_S, _X = _SECRET_PIECE, _X_PIECE

RECIPES: dict[str, Case] = {
    # Finding 1: a leading `@` outside a URL, a compatibility separator, a short value under an explicit label.
    "leading-at-without-a-url": _whole(f"note token=@{_S}{_X} end"),
    "leading-at-after-a-colon": _whole(f"handle token:@{_S}{_X}"),
    "leading-at-after-a-blank": _whole(f"token: @{_S} {_X}"),
    "leading-at-after-equals": _whole(f"api_key=@{_S}{_X}"),
    "fullwidth-colon": _whole(f"token\uff1a{_S} {_X}"),
    "fullwidth-equals-and-ideographic-spaces": _whole(f"client_secret\u3000\uff1d\u3000{_S} {_X}"),
    "small-colon": _whole(f"token\ufe55{_S} {_X}"),
    "double-colon-equals-sign": _whole(f"token\u2a74{_S} {_X}"),
    "fullwidth-arrow": _whole(f"'secret' \uff1d\uff1e '{_S} {_X}'"),
    "ratio-sign": _whole(f"token \u2236 {_S} {_X}"),
    "one-character-value": planted(f"token: {fill(ALNUM, 1)}", fill(ALNUM, 1)),
    "three-character-value": planted(f"api_key = {fill(ALNUM, 3)}", fill(ALNUM, 3)),
    "short-vendor-value": planted(f"datadog = {fill(ALNUM, 4)}", fill(ALNUM, 4)),
    # Finding 2: quote styles the old reader closed early.
    "triple-double-quotes": _whole(f'token = """{_S}""" {_X}'),
    "triple-single-quotes": _whole(f"secret = '''{_S}''' {_X}"),
    "yaml-doubled-single-quote": _whole(f"token: '{_S}'' {_X}'"),
    "csv-doubled-double-quote": _whole(f'api_key = "{_S}"" {_X}"'),
    "escaped-backslash-before-the-quote": _whole(f'token = "{_S}\\\\" {_X}"'),
    # Finding 3: a block indicator, then a comment.
    "block-indicator-and-a-comment": _whole(f"client_secret: |  # note\n  {_S}\n  {_X}"),
    "folded-block-indent-and-a-comment": _whole(f"token: >-2 # note\n   {_S}\n   {_X}"),
    "kept-block-and-a-comment": _whole(f"api_key: |+ #\n {_S}\n\n {_X}\n"),
    # Finding 4: a header's continuation lines.
    "digest-continuation-lines": planted(
        f'Authorization: Digest username="tok-EXAMPLE",\n  response="{_RESPONSE}",\n\tnonce="{_NONCE}"',
        _RESPONSE,
        _NONCE,
    ),
    "header-continuation-line": _whole(f"X-Api-Key: {_S}\n {_X}"),
    # Finding 5: YAML and JSON spacing before a Kubernetes Secret's `data` colon.
    "kubernetes-blank-before-data-colon": _whole(f"kind: Secret\ndata :\n  db: {_S}\n  dc: {_X}"),
    "kubernetes-tab-before-string-data-colon": _whole(f"kind : Secret\nstringData\t:\n  db: {_S} {_X}"),
    "kubernetes-json": _whole(f'{{"kind": "Secret", "data": {{"db": "{_S}", "dc": "{_X}"}}}}'),
    "kubernetes-fullwidth-colon": _whole(f"kind\uff1a Secret\ndata\uff1a\n  db: {_S} {_X}"),
    # Finding 6: the value attribute before the key attribute that names the secret.
    "nuget-value-first": _whole(f'<add value="{_S} {_X}" key="{_NUGET_KEY}">'),
    "nuget-value-first-wrapped": _whole(f'<add\n    value="{_S} {_X}"\n    key="{_NUGET_KEY}">'),
    "nuget-encrypted-value-first": _whole(f"<add value='{_S}{_X}' key='{_LOGIN_WORD.title()}'>"),
    "ecs-value-before-name": _whole(f'{{"value": "{_S} {_X}", "name": "DB_{_LOGIN_WORD.upper()}"}}'),
    "kubernetes-env-name-then-value": _whole(f"env:\n- name: API_TOKEN\n  value: {_S} {_X}"),
    # Rule 2: a comment, a backslash continuation and a value on the next line go with it.
    "comment-after-the-value": _whole(f"token = {_S} # {_X}"),
    "backslash-continuation": _whole(f"TOKEN={_S}\\\n{_X}"),
    "value-on-the-next-lines": _whole(f"secret:\n  {_S}\n  {_X}"),
    "many-quotes-before-the-operator": _whole(f"token{chr(34) * 7} = {_S} {_X}"),
    # Round 4 audit: a quote the value opens and leaves open runs on to its close, at any indentation; a subscript
    # is part of its key; an option takes its value after blanks.
    "triple-quotes-over-lines": _whole(f"secret = '''{_S}\n{_X}'''"),
    "prefixed-triple-quotes-over-lines": _whole(f'    token = r"""{_S}\n{_X}\n"""\nkept = 1'),
    "flow-string-over-lines": _whole(f'token: "{_S}\n{_X}"'),
    "doubled-quote-string-over-lines": _whole(f"token: '{_S}''\n{_X}'"),
    "escaped-quote-string-over-lines": _whole(f'token: "{_S}\\"\n{_X}"'),
    "triple-quotes-holding-a-quote-over-lines": _whole(f"secret = '''{_S}'s\n{_X}'''"),
    "fullwidth-letter-after-an-ordinary-prefix": _whole(f'<add name="author\uff49zation" value={_S} {_X}>'),
    "fullwidth-letter-ends-no-ordinary-word": _whole(f"author\uff49zed: {_S} {_X}"),
    "subscripted-key": _whole(f"api_keys[0] = {_S} {_X}"),
    "option-then-blank": _whole(f"tool --api-key {_S} {_X}"),
    "option-then-ideographic-space": _whole(f"tool --client-secret\u3000{_S} {_X}"),
    "vendor-option-then-tab": _whole(f"tool --datadog-key\t{_S} {_X}"),
}
RECIPES_NAMED = sorted(
    case_id
    for case_id, case in RECIPES.items()
    if _name_holds(case.line) and min(map(len, case.planted)) >= 3  # a shorter piece is in any finding's text
)


@pytest.mark.parametrize("case_id", sorted(RECIPES))
def test_a_review_r2_recipe_shows_no_piece_in_the_log(
    case_id: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    case = RECIPES[case_id]
    first, end = _written(anchor, project, home, f"before {case.line}").split("\n")
    assert _shown_pieces(case, first) == [], first
    assert first == _GONE and end == ""


@pytest.mark.parametrize("case_id", RECIPES_NAMED)
def test_a_review_r2_recipe_shows_no_piece_in_a_file_name_finding(
    case_id: str, anchor: ProjectAnchor, project: Path
) -> None:
    case = RECIPES[case_id]
    finding = _path_finding(anchor, project, case.line)
    assert finding.path is not None and REMOVED in finding.path, finding
    assert _shown_pieces(case, finding.path, repr(finding), finding.model_dump_json()) == []


@pytest.mark.parametrize("case_id", RECIPES_NAMED)
def test_a_review_r2_recipe_shows_no_piece_in_a_state_directory_finding(
    case_id: str, project: Path, home: Path
) -> None:
    case = RECIPES[case_id]
    finding = _state_finding(project, home, case.line)
    assert finding.host_path is None or REMOVED in finding.host_path, finding
    assert _shown_pieces(case, str(finding.host_path), repr(finding), finding.model_dump_json()) == []


# Round 4 property tests: labels from the table in any case and compatibility form, every separator form, any
# quoting, comments, block indicators, deeper-indented lines and attribute pairs; and lines with no label.

_LABELS = sorted(
    {
        needle
        for rule in rules.RULES
        if isinstance(rule, rules.Assign | rules.Authorization)
        for needle in rule.needles
    }
)
_PIECES = ("SECRETMARK", "XXXXXX")
"""What a generated value is made of; neither may be shown."""
_SEPARATORS = (":", "=", "=>", ":=", "+=", "?=", "::=", "==", ">", ",", "\uff1a", "\uff1d", "\ufe55")
_SEPARATORS += ("\ufe66", "\u2a74", "\uff1d\uff1e", "\u2236")
_BLANKS = ("", " ", "\t", "   ", "\u3000", "\u00a0")
_JOINS = (" ", "!", "#", ";", ",", "\\", "'", '"', "@", "&", "%", "")
_PLAIN_WORDS = ("lobster", "monkey", "donkey", "turkey", "keyboard", "tokenizer", "authority", "secretary")
_PLAIN_WORDS += ("capital", "global", "nonlinear", "assembly", "bracket", "step", "river", "stone", "garden")
_PLAIN_JOINS = (" ", "=", ": ", ".", "-", "_", ", ", " = ", "\n", "\n  ", "\n\t")


def _forms(char: str) -> list[str]:
    """The spellings of one character of a label: either case, and its fullwidth compatibility form."""
    if char == " ":
        return [" ", "\u3000"]
    found = [char.lower(), char.upper()] if char.isalpha() else [char]
    return [*found, chr(ord(char) - 0x21 + 0xFF01)] if "!" <= char <= "~" else found


@st.composite
def _label(draw: st.DrawFn) -> str:
    word = draw(st.sampled_from(_LABELS))
    return "".join(draw(st.sampled_from(_forms(char))) for char in word)


@st.composite
def _value(draw: st.DrawFn) -> str:
    pieces = draw(st.lists(st.sampled_from(_PIECES), min_size=1, max_size=3))
    return draw(st.sampled_from(_JOINS)).join(pieces)


def _quoted(style: str, value: str) -> str:
    if style.endswith("over-lines"):
        value = value.translate(str.maketrans("'\"\\", "   "))  # a bare quote of its kind would close it
    quotes = {
        "none": "{}",
        "single": "'{}'",
        "double": '"{}"',
        "triple": '"""{}"""',
        "triple-single": "'''{}'''",
        "doubled-single": "'{0}''{0}'",
        "doubled-double": '"{0}""{0}"',
        "backslash": '"{0}\\" {0}"',
        "unterminated": '"{}',
        "triple-over-lines": "'''{0}\n{0}'''",
        "open-over-lines": '"{0}\n{0}"',
    }
    return quotes[style].format(value)


@st.composite
def _labelled_lines(draw: st.DrawFn) -> str:
    """A line that holds a label from the table and a value made of `_PIECES`, in one of many shapes."""
    indent = " " * draw(st.integers(0, 3))
    label, value = draw(_label()), draw(_value())
    style = draw(st.sampled_from(("none", "single", "double", "triple", "triple-single", "doubled-single")))
    style = draw(st.sampled_from((style, "doubled-double", "backslash", "unterminated", "triple-over-lines")))
    style = draw(st.sampled_from((style, style, "open-over-lines")))
    shape = draw(st.sampled_from(("assignment", "block", "key-first", "value-first", "option")))
    before, after = draw(st.sampled_from(_BLANKS)), draw(st.sampled_from(_BLANKS))
    separator = draw(st.sampled_from(_SEPARATORS))
    comment = draw(st.sampled_from(("", " # note", " -- note")))
    if shape == "assignment":
        line = f"{indent}{label}{before}{separator}{after}{_quoted(style, value)}{comment}"
    elif shape == "block":
        line = f"{indent}{label}{before}{separator}{after}{draw(st.sampled_from(('|', '>-', '|2', '>+')))}{comment}"
    elif shape == "option":
        option = "-".join(label.replace("\u3000", " ").split())
        line = f"{indent}tool --{option}{draw(st.sampled_from(_BLANKS[1:]))}{_quoted(style, value)}{comment}"
    else:
        attribute = f'{draw(st.sampled_from(("key", "name", "Name", "ParameterKey")))}="{label}"'
        pair = (attribute, f"value={_quoted(style, value)}")
        line = f"{indent}<add {' '.join(pair if shape == 'key-first' else reversed(pair))}>{comment}"
    deeper = draw(st.lists(st.sampled_from((" ", "  ", "\t", "    ")), max_size=3))
    lines = [f"{indent}{step}{draw(_value())}" for step in deeper]
    return "\n".join((line, *lines)) if shape != "block" or lines else f"{line}\n{indent} {value}"


def _shows_a_piece(*texts: str) -> list[str]:
    return [piece for piece in _PIECES for text in texts if piece in text]


def test_no_labelled_value_reaches_the_log_whatever_its_shape(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """The invariant, generated: no piece of a labelled value or its deeper lines reaches `StorageLog.write`."""
    log = create_log(anchor, "storage.log")
    assert isinstance(log, StorageLog), log

    @settings(max_examples=400, derandomize=True, database=None, deadline=None)
    @given(line=_labelled_lines())
    def write(line: str) -> None:
        log.write(_MSG, path=name_of(line))
        assert _shows_a_piece(persisted.read().decode()) == [], line

    path = project / ".benchhand" / "logs" / "storage.log"
    with log, path.open("rb") as persisted:
        write()


def test_no_labelled_value_reaches_a_finding_whatever_its_shape(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    """The same, as a file name below `logs/` and as a state directory: in each finding's fields and `repr`."""
    count = itertools.count()

    @settings(max_examples=60, derandomize=True, database=None, deadline=None)
    @given(line=_labelled_lines().filter(_name_holds))
    def plant(line: str) -> None:
        folder = f"c{next(count)}"
        named = _path_finding(anchor, project, f"{folder}/{line}")
        state = _state_finding(project, home, f"{folder}/{line}")
        for finding in (named, state):
            shown = (str(finding.path), str(finding.host_path), repr(finding), finding.model_dump_json())
            assert _shows_a_piece(*shown) == [], (line, finding)

    plant()


@st.composite
def _plain_lines(draw: st.DrawFn) -> str:
    """A line of ordinary words, the round-4 rule-5 words among them, joined by separators and line breaks."""
    words = draw(st.lists(st.sampled_from(_PLAIN_WORDS), min_size=1, max_size=6))
    joins = [draw(st.sampled_from(_PLAIN_JOINS)) for _ in words[1:]]
    return words[0] + "".join(join + word for join, word in zip(joins, words[1:], strict=True))


def test_a_line_with_no_label_is_written_byte_for_byte(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    log = create_log(anchor, "storage.log")
    assert isinstance(log, StorageLog), log

    @settings(max_examples=300, derandomize=True, database=None, deadline=None)
    @given(line=_plain_lines())
    def write(line: str) -> None:
        assert not rules.verdict(line).hit, line
        log.write(_MSG, path=name_of(line))
        assert persisted.read().decode() == f"{_PREFIX}{_name_shown(line)}\n"

    path = project / ".benchhand" / "logs" / "storage.log"
    with log, path.open("rb") as persisted:
        write()


def test_a_name_with_no_label_is_shown_byte_for_byte(
    anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    count = itertools.count()

    @settings(max_examples=40, derandomize=True, database=None, deadline=None)
    @given(line=_plain_lines())
    def plant(line: str) -> None:
        folder = f"c{next(count)}"
        path = _path_finding(anchor, project, f"{folder}/{line}").path
        host_path = _state_finding(project, home, f"{folder}/{line}").host_path
        if privacy._is_refused_word(line):  # a whole-name refusal is one `[removed]` (bhn-gqey.11, Q4)
            assert (
                path == REMOVED and host_path is not None and host_path.startswith(f"~/{folder}/{REMOVED}/")
            )
            return
        shown = line if privacy.shown_component(line) == line else REMOVED  # the shape rule, not a row
        assert path is not None and path.endswith(f"{folder}/{shown}") and REDACTED not in path
        assert host_path is not None and host_path.startswith(f"~/{folder}/{shown}/"), host_path
        assert REDACTED not in host_path

    plant()


# Linear work (the scan is no regular expression; each row's work is bounded per character).

WORK_PER_CHAR = 64
"""The most work a row may take per character of a line, whatever the line holds."""


def _adversarial(needle: str, size: int) -> Iterator[str]:
    """Lines that make a naive scan rescan: the needle over and over, bare, after an operator, before a long run
    or a near-miss run, a quote, an escape or a gap that never closes, an invisible character, and runs with no
    needle at all."""
    for unit in (
        needle,
        f"{needle}=",
        f"{needle}: ",
        f"{needle}{'A' * 7} ",
        f"{needle}-{needle}.",
        f"{needle} ",
        f'{needle}="',
        f"{needle}= '\\",
        f"{needle}:{' ' * 9}",
        f'{needle}: "{needle}=\\"',
        f"{needle}\u200b= ",
        f"{needle}{'9' * 7}:",
        f"{needle}: |\n  ",
        f"{needle}:\n{' ' * 7}",
        f'{needle}="""\'\'',
        f"<add value=x {needle}='{needle}' ",
    ):
        yield (unit * (size // len(unit) + 1))[:size]
    yield needle + "A" * size
    yield needle + "=" + " " * size
    yield needle + '="' + "\\" * size
    yield needle + "=" + '"' * size
    yield "A" * size
    yield "-" * size + "begin"
    yield _staircase(needle, size, rising=True)
    yield _staircase(needle, size, rising=False)
    yield needle * (size // (2 * len(needle))) + '"' * (size // 2)


def _staircase(needle: str, size: int, *, rising: bool) -> str:
    """Labelled lines, each indented one more than the last (or one less), so every label heads a block that
    holds all the lines after it."""
    lines: list[str] = []
    while sum(map(len, lines)) < size:
        lines.append(f"{' ' * len(lines)}{needle}: x\n")
    return "".join(lines if rising else reversed(lines))[:size]


@pytest.mark.parametrize(
    "index", range(len(rules.RULES)), ids=lambda index: "-".join(rules.RULES[index].ids)[:60]
)
def test_each_rule_takes_linear_work_on_an_adversarial_line(index: int) -> None:
    rule = rules.RULES[index]
    for needle in rule.needles:
        for line in _adversarial(needle, 4096):
            found = rules.find(line, (rule,))
            # Three views at most (bhn-gqey.3), each read by the row, plus the cost of building them.
            _, view_work = rules.views(line)
            assert found.work <= 3 * WORK_PER_CHAR * len(line) + view_work, (needle, line[:40], found.work)


def test_the_whole_table_takes_linear_work_and_scales_with_the_line() -> None:
    """The table's work on twice the line is at most about twice its work on the line."""
    unit = (
        f'token: A ghp_A AKIA -----BEGIN {_PRIVATE}----- kind: secret data: ey. Authorization: Digest a="b"'
        " 12345: /bot12345 token='a\\' se\u200bcret= \n  api_key: |\n    x\n<add value=x key='token'/> "
    )
    short, long = (unit * 64)[:4096], (unit * 128)[:8192]
    work_short, work_long = rules.find(short).work, rules.find(long).work
    assert work_long <= 2.2 * work_short
    assert work_long <= WORK_PER_CHAR * len(rules.RULES) * len(long)
