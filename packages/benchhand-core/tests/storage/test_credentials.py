# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Non-URL credentials in storage log lines and findings (spec 003, FR-065; CWE-532): each gitleaks default rule's
credential form, written by `StorageLog.write` and planted in a file name and a state directory, reaches neither the
written bytes nor a finding; a line without one is written whole; and the scan's work is linear.

Every credential-shaped value here is built at run time from `SECRETMARK` and `X` (or the digits and hex letters a
format needs), so no source line holds one."""

from __future__ import annotations

import string
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from benchhand_contracts import Finding
from benchhand_core.storage import ProjectLayout, StateOpening, StateUnavailable, storage_registry
from benchhand_core.storage import credentials as rules
from benchhand_core.storage.logs import StorageLog, create_log
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot
from benchhand_core.storage.privacy import REDACTED, escaped, redacted, scrubbed
from benchhand_core.storage.state import StateDatabase

ALNUM = string.ascii_letters + string.digits
UPPER = string.ascii_uppercase + string.digits
HEX = string.hexdigits
DIGITS = string.digits
WORD = ALNUM + "_-"
B64 = ALNUM + "+/="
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
    """A token in a provider's format: a prefix and `size` characters; one fewer is no token."""
    return Case(prefix + fill(chars, size), (fill(chars, size),), prefix + fill(chars, size - 1))


def kv(key: str, size: int, chars: str = ALNUM, clean: int | None = None) -> Case:
    """A `key = value` pair whose value is `size` characters long; with one fewer, or `clean`, it is no secret."""
    value = fill(chars, size)
    return Case(f"{key} = {value}", (value,), f"{key} = {fill(chars, size - 1 if clean is None else clean)}")


def parts(*pieces: str, clean: str) -> Case:
    """A token built of literal and filled pieces; no filled piece may be written."""
    return Case("".join(pieces), tuple(piece for piece in pieces if isinstance(piece, Filled)), clean)


def _pem(label: str) -> str:
    return f"{'-' * 5}{label}{'-' * 5}"


_BEDROCK = "bedrock-api-key-" + "YmVkcm9jay5hbWF6b25hd3MuY29t"
_DASHES = "-" * 5

# Each id of gitleaks' default rule set that a row covers, with one line that holds its form and one that holds
# none: what gitleaks flags, written here from the provider's public format.
CASES: dict[str, Case] = {
    "1password-secret-key": tok("A3-", WORD, 36),
    "1password-service-account-token": tok("ops_eyJ", B64, 250),
    "adafruit-api-key": kv("adafruit", 32),
    "adobe-client-id": kv("adobe", 32),
    "adobe-client-secret": tok("p8e-", ALNUM, 32),
    "age-secret-key": tok("AGE-SECRET-KEY-1", UPPER, 58),
    "airtable-api-key": kv("airtable", 17),
    "airtable-personnal-access-token": parts(
        "pat", fill(ALNUM, 14), ".", fill(HEX, 64), clean=f"pat{fill(ALNUM, 14)}-{fill(HEX, 64)}"
    ),
    "algolia-api-key": kv("algolia", 32),
    "alibaba-access-key-id": tok("LTAI", ALNUM, 20),
    "alibaba-secret-key": kv("alibaba", 30),
    "anthropic-admin-api-key": tok("sk-ant-admin01-", WORD, 95),
    "anthropic-api-key": tok("sk-ant-api03-", WORD, 95),
    "artifactory-api-key": tok("AKCp", ALNUM, 69),
    "artifactory-reference-token": tok("cmVmd", ALNUM, 59),
    "asana-client-id": kv("asana", 16, DIGITS),
    "asana-client-secret": kv("asana", 32, clean=15),
    "atlassian-api-token": kv("jira", 24),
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
    "aws-amazon-bedrock-api-key-long-lived": tok("ABSK", B64, 109),
    "aws-amazon-bedrock-api-key-short-lived": Case(
        _BEDROCK + fill(B64, 20), (_BEDROCK, fill(B64, 20)), f"bedrock-api-key-{fill(B64, 20)}"
    ),
    "azure-ad-client-secret": parts(
        fill(ALNUM, 3), "8Q~", fill(ALNUM, 31), clean=f"{fill(ALNUM, 3)}8Q~{fill(ALNUM, 30)}"
    ),
    "beamer-api-token": kv("beamer", 46),
    "bitbucket-client-id": kv("bitbucket", 32),
    "bitbucket-client-secret": kv("bitbucket", 64, clean=31),
    "bittrex-access-key": kv("bittrex", 32),
    "bittrex-secret-key": kv("bittrex", 32),
    "cisco-meraki-api-key": kv("meraki", 40, HEX),
    "clickhouse-cloud-api-secret-key": tok("4b1d", ALNUM, 38),
    "clojars-api-token": tok("CLOJARS_", ALNUM, 60),
    "cloudflare-api-key": kv("cloudflare", 40, clean=36),
    "cloudflare-global-api-key": kv("cloudflare", 37, HEX),
    "cloudflare-origin-ca-key": parts(
        "v1.0-", fill(HEX, 24), "-", fill(HEX, 146), clean=f"v1.0-{fill(HEX, 24)}-{fill(HEX, 145)}"
    ),
    "codecov-access-token": kv("codecov", 32),
    "cohere-api-token": kv("cohere", 40),
    "coinbase-access-token": kv("coinbase", 64),
    "confluent-access-token": kv("confluent", 16),
    "confluent-secret-key": kv("confluent", 64, clean=15),
    "contentful-delivery-api-token": kv("contentful", 43),
    "curl-auth-header": Case(
        f"curl -H 'Authorization: Bearer {fill(ALNUM, 16)}'",
        (fill(ALNUM, 16),),
        "Authorization header missing",
    ),
    "curl-auth-user": Case(f"curl -u tok-EXAMPLE:{fill(ALNUM, 12)}", (fill(ALNUM, 12),), "sort -u names.txt"),
    "databricks-api-token": tok("dapi", HEX, 32),
    "datadog-access-token": kv("datadog", 40),
    "defined-networking-api-token": kv("dnkey", 85, clean=7),
    "digitalocean-access-token": tok("doo_v1_", HEX, 64),
    "digitalocean-pat": tok("dop_v1_", HEX, 64),
    "digitalocean-refresh-token": tok("dor_v1_", HEX, 64),
    "discord-api-token": kv("discord", 64, HEX, clean=17),
    "discord-client-id": kv("discord", 18, DIGITS),
    "discord-client-secret": kv("discord", 32, clean=17),
    "doppler-api-token": tok("dp.pt.", ALNUM, 43),
    "droneci-access-token": kv("droneci", 32),
    "dropbox-api-token": kv("dropbox", 15),
    "dropbox-long-lived-api-token": kv("dropbox", 64, clean=14),
    "dropbox-short-lived-api-token": kv("dropbox", 138, clean=14),
    "duffel-api-token": tok("duffel_test_", WORD, 43),
    "dynatrace-api-token": parts(
        "dt0c01.", fill(ALNUM, 24), ".", fill(ALNUM, 64), clean=f"dt0c01.{fill(ALNUM, 24)}.{fill(ALNUM, 63)}"
    ),
    "easypost-api-token": tok("EZAK", ALNUM, 54),
    "easypost-test-api-token": tok("EZTK", ALNUM, 54),
    "etsy-access-token": kv("etsy", 24),
    "facebook-access-token": parts(
        fill(DIGITS, 15), "|", fill(WORD, 27), clean=f"{fill(DIGITS, 14)}|{fill(WORD, 27)}"
    ),
    "facebook-page-access-token": tok("EAAM", ALNUM, 100),
    "facebook-secret": kv("facebook", 32, HEX),
    "fastly-api-token": kv("fastly", 32),
    "finicity-api-token": kv("finicity", 32, HEX, clean=19),
    "finicity-client-secret": kv("finicity", 20),
    "finnhub-access-token": kv("finnhub", 20),
    "flickr-access-token": kv("flickr", 32),
    "flutterwave-encryption-key": tok("FLWSECK_TEST-", HEX, 12),
    "flutterwave-public-key": tok("FLWPUBK_TEST-", WORD, 32),
    "flutterwave-secret-key": Case(
        f"FLWSECK_TEST-{fill(HEX, 32)}-X", (fill(HEX, 32),), f"FLWSECK_TEST-{fill(HEX, 11)}"
    ),
    "flyio-access-token": tok("fo1_", WORD, 43),
    "frameio-api-token": tok("fio-u-", WORD, 64),
    "freemius-secret-key": Case(
        f'"secret_key" => "sk_{fill(ALNUM, 29)}"',
        (fill(ALNUM, 29),),
        f'"secret_key" => "sk_{fill(ALNUM, 4)}"',
    ),
    "freshbooks-access-token": kv("freshbooks", 64),
    "gcp-api-key": tok("AIza", WORD, 35),
    "generic-api-key": kv("client_secret", 10),
    "github-app-token": tok("ghu_", ALNUM, 36),
    "github-fine-grained-pat": tok("github_pat_", WORD, 82),
    "github-oauth": tok("gho_", ALNUM, 36),
    "github-pat": tok("ghp_", ALNUM, 36),
    "github-refresh-token": tok("ghr_", ALNUM, 36),
    "gitlab-cicd-job-token": tok("glcbt-", WORD, 22),
    "gitlab-deploy-token": tok("gldt-", WORD, 20),
    "gitlab-feature-flag-client-token": tok("glffct-", WORD, 20),
    "gitlab-feed-token": tok("glft-", WORD, 20),
    "gitlab-incoming-mail-token": tok("glimt-", WORD, 25),
    "gitlab-kubernetes-agent-token": tok("glagent-", WORD, 50),
    "gitlab-oauth-app-secret": tok("gloas-", WORD, 64),
    "gitlab-pat": tok("glpat-", WORD, 20),
    "gitlab-pat-routable": parts(
        "glpat-", fill(WORD, 27), ".", fill(ALNUM, 9), clean=f"glpat-{fill(WORD, 19)}"
    ),
    "gitlab-ptt": tok("glptt-", HEX, 40),
    "gitlab-rrt": tok("GR1348941", WORD, 20),
    "gitlab-runner-authentication-token": tok("glrt-", WORD, 20),
    "gitlab-runner-authentication-token-routable": parts(
        "glrt-t1_", fill(WORD, 27), ".", fill(ALNUM, 9), clean=f"glrt-{fill(WORD, 19)}"
    ),
    "gitlab-scim-token": tok("glsoat-", WORD, 20),
    "gitlab-session-cookie": tok("_gitlab_session=", ALNUM, 32),
    "gitter-access-token": kv("gitter", 40),
    "gocardless-api-token": kv("gocardless", 45),
    "grafana-api-key": tok("eyJrIjoi", ALNUM, 70),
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
        fill(ALNUM, 14), ".atlasv1.", fill(WORD, 60), clean=f"{fill(ALNUM, 13)}.atlasv1.{fill(WORD, 60)}"
    ),
    "hashicorp-tf-password": Case(
        f'password = "{fill(ALNUM, 8)}"', (fill(ALNUM, 8),), f'password = "{fill(ALNUM, 7)}"'
    ),
    "heroku-api-key": kv("heroku", 36, HEX),
    "heroku-api-key-v2": tok("HRKU-AA", WORD, 58),
    "hubspot-api-key": kv("hubspot", 36, HEX),
    "huggingface-access-token": tok("hf_", ALNUM, 34),
    "huggingface-organization-api-token": tok("api_org_", ALNUM, 34),
    "infracost-api-token": tok("ico-", ALNUM, 32),
    "intercom-api-key": kv("intercom", 60),
    "intra42-client-secret": tok("s-s4t2ud-", HEX, 64),
    "jfrog-api-key": kv("jfrog", 73, clean=63),
    "jfrog-identity-token": kv("artifactory", 64),
    "jwt": parts(
        "ey",
        fill(ALNUM, 17),
        ".ey",
        fill(ALNUM, 17),
        ".",
        fill(ALNUM, 10),
        clean=f"ey{fill(ALNUM, 17)}.ab{fill(ALNUM, 17)}",
    ),
    "jwt-base64": tok("ZXlK", ALNUM, 46),
    "kraken-access-token": kv("kraken", 80),
    "kubernetes-secret-yaml": Case(
        f"kind: Secret\ndata:\n  db: {fill(B64, 16)}",
        (fill(B64, 16),),
        f"kind: ConfigMap\ndata:\n  db: {fill(B64, 16)}",
    ),
    "kucoin-access-token": kv("kucoin", 24, HEX),
    "kucoin-secret-key": kv("kucoin", 36, HEX, clean=23),
    "launchdarkly-access-token": kv("launchdarkly", 40),
    "linear-api-key": tok("lin_api_", ALNUM, 40),
    "linear-client-secret": kv("linear", 32, HEX),
    "linkedin-client-id": kv("linkedin", 14),
    "linkedin-client-secret": kv("linked_in", 16, clean=13),
    "lob-api-key": kv("lob", 40),
    "lob-pub-api-key": kv("lob", 40),
    "looker-client-id": kv("looker", 20),
    "looker-client-secret": kv("looker", 24, clean=19),
    "mailchimp-api-key": kv("mailchimp", 37),
    "mailgun-private-api-token": kv("mailgun", 36),
    "mailgun-pub-key": kv("mailgun", 39, clean=35),
    "mailgun-signing-key": kv("mailgun", 50, clean=35),
    "mapbox-api-token": kv("mapbox", 86, clean=84),
    "mattermost-access-token": kv("mattermost", 26),
    "maxmind-license-key": parts(
        fill(ALNUM, 6), "_", fill(ALNUM, 29), "_mmk", clean=f"{fill(ALNUM, 5)}_{fill(ALNUM, 29)}_mmk"
    ),
    "messagebird-api-token": kv("messagebird", 25),
    "messagebird-client-id": kv("message_bird", 36, HEX, clean=24),
    "microsoft-teams-webhook": tok("webhook.office.com/webhookb2/", WORD, 73),
    "netlify-access-token": kv("netlify", 40),
    "new-relic-browser-api-token": kv("newrelic", 24),
    "new-relic-insert-key": kv("new-relic", 37, clean=23),
    "new-relic-user-api-id": kv("new_relic", 64, clean=23),
    "new-relic-user-api-key": kv("newrelic", 32, clean=23),
    "notion-api-token": tok("ntn_", ALNUM, 46),
    "npm-access-token": tok("npm_", ALNUM, 36),
    "nuget-config-password": Case(
        f'<add key="ClearTextPassword" value="{fill(ALNUM, 8)}">',
        (fill(ALNUM, 8),),
        f'<add key="User" value="{fill(ALNUM, 8)}">',
    ),
    "nytimes-access-token": kv("nytimes", 32),
    "octopus-deploy-api-key": tok("API-", UPPER, 26),
    "okta-access-token": kv("okta", 42),
    "openai-api-key": parts(
        "sk-proj-",
        fill(ALNUM, 20),
        "T3BlbkFJ",
        fill(ALNUM, 20),
        clean=f"sk-proj-{fill(ALNUM, 20)}T3BlbkFJ{fill(ALNUM, 19)}",
    ),
    "openshift-user-token": tok("sha256~", WORD, 43),
    "perplexity-api-key": tok("pplx-", ALNUM, 48),
    "plaid-api-token": kv("plaid", 60, clean=23),
    "plaid-client-id": kv("plaid", 24),
    "plaid-secret-key": kv("plaid", 30, clean=23),
    "planetscale-api-token": tok("pscale_tkn_", WORD, 32),
    "planetscale-oauth-token": tok("pscale_oauth_", WORD, 32),
    "planetscale-password": tok("pscale_pw_", WORD, 32),
    "postman-api-token": parts(
        "PMAK-", fill(HEX, 24), "-", fill(HEX, 34), clean=f"PMAK-{fill(HEX, 24)}-{fill(HEX, 33)}"
    ),
    "prefect-api-token": tok("pnu_", ALNUM, 36),
    "private-key": Case(
        f"{_pem('BEGIN RSA PRIVATE KEY')}{fill(B64, 64)}{_pem('END RSA PRIVATE KEY')}",
        (fill(B64, 64),),
        f"{_pem('BEGIN PUBLIC KEY')}{fill(B64, 64)}{_pem('END PUBLIC KEY')}",
    ),
    "privateai-api-token": kv("privateai", 32),
    "pulumi-api-token": tok("pul-", HEX, 40),
    "pypi-upload-token": tok("pypi-AgEIcHlwaS5vcmc", WORD, 50),
    "rapidapi-access-token": kv("rapidapi", 50, clean=9),
    "readme-api-token": tok("rdme_", ALNUM, 70),
    "rubygems-api-token": tok("rubygems_", HEX, 48),
    "scalingo-api-token": tok("tk-us-", WORD, 48),
    "sendbird-access-id": kv("sendbird", 36, HEX),
    "sendbird-access-token": kv("sendbird", 40, HEX, clean=35),
    "sendgrid-api-token": tok("SG.", WORD, 66),
    "sendinblue-api-token": parts(
        "xkeysib-", fill(HEX, 64), "-", fill(ALNUM, 16), clean=f"xkeysib-{fill(HEX, 64)}-{fill(ALNUM, 15)}"
    ),
    "sentry-access-token": kv("sentry", 64, HEX),
    "sentry-org-token": tok("sntrys_eyJpYXQiO", B64, 36),
    "sentry-user-token": tok("sntryu_", HEX, 64),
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
        clean=f"BUNDLE_GEMS__CONTRIBSYS__COM: {fill(HEX, 7)}:{fill(HEX, 8)}",
    ),
    "sidekiq-sensitive-url": parts(
        fill(HEX, 8), ":", fill(HEX, 8), "@gems.contribsys.com", clean=f"{fill(HEX, 17)} gems.contribsys.com"
    ),
    "slack-app-token": tok("xapp-", WORD, 7),
    "slack-bot-token": parts(
        "xoxb-", fill(DIGITS, 10), "-", fill(DIGITS, 10), fill(ALNUM, 4), clean=f"xoxb-{fill(WORD, 20)}"
    ),
    "slack-config-access-token": Case(
        f"xoxe.xoxb-{fill(WORD, 165)}", (fill(WORD, 165),), f"xoxe.xoxb-{fill(WORD, 20)}"
    ),
    "slack-config-refresh-token": Case(
        f"xoxe-{fill(WORD, 148)}", (fill(WORD, 148),), f"xoxe-{fill(WORD, 60)}"
    ),
    "slack-legacy-bot-token": Case(f"xoxb-{fill(WORD, 27)}", (fill(WORD, 27),), f"xoxb-{fill(WORD, 20)}"),
    "slack-legacy-token": tok("xoxs-", WORD, 7),
    "slack-legacy-workspace-token": tok("xoxa-", WORD, 8),
    "slack-user-token": tok("xoxp-", WORD, 61),
    "slack-webhook-url": tok("hooks.slack.com/services/", B64, 43),
    "snyk-api-token": kv("snyk", 36, HEX),
    "sonar-api-token": kv("sonar", 40),
    "sourcegraph-access-token": tok("sgp_", WORD, 40),
    "square-access-token": tok("sq0atp-", WORD, 22),
    "squarespace-access-token": kv("squarespace", 36, HEX),
    "stripe-access-token": tok("sk_live_", ALNUM, 10),
    "sumologic-access-id": kv("sumo", 14),
    "sumologic-access-token": kv("sumo", 64, clean=13),
    "telegram-bot-api-token": parts(
        "telegram = ",
        fill(DIGITS, 5),
        ":A",
        fill(ALNUM, 34),
        clean=f"telegram = {fill(DIGITS, 5)}:A{fill(ALNUM, 33)}",
    ),
    "travisci-access-token": kv("travis", 22),
    "twilio-api-key": tok("SK", HEX, 32),
    "twitch-api-token": kv("twitch", 30),
    "twitter-access-secret": kv("twitter", 45, clean=24),
    "twitter-access-token": kv("twitter", 36, clean=24),
    "twitter-api-key": kv("twitter", 25),
    "twitter-api-secret": kv("twitter", 50, clean=24),
    "twitter-bearer-token": kv("twitter", 102, clean=24),
    "typeform-api-token": kv("typeform", 63),
    "vault-batch-token": tok("hvb.", WORD, 138),
    "vault-service-token": tok("hvs.", WORD, 90),
    "yandex-access-token": kv("yandex", 92, clean=38),
    "yandex-api-key": kv("yandex", 39),
    "yandex-aws-access-token": kv("yandex", 40, clean=38),
    "zendesk-secret-key": kv("zendesk", 40),
}

# More forms of rules with more than one: each must be written without its credential too.
FORMS: dict[str, Case] = {
    "atlassian-prefix": tok("ATATT3", WORD, 186),
    "aws-a3t": Case(f"A3T{fill(UPPER, 17)}", (fill(UPPER, 17),), f"A3T{fill(UPPER, 15)}"),
    "flyio-machine": tok("fm2_", B64, 100),
    "vault-legacy": tok("s.", ALNUM, 24),
    "sourcegraph-mentioned": Case(
        f"sourcegraph returned {fill(HEX, 40)}", (fill(HEX, 40),), f"sourcegraph returned {fill(HEX, 39)}"
    ),
    "authorization-basic": Case(
        f"Authorization: Basic {fill(B64, 12)}", (fill(B64, 12),), "Authorization: Basic"
    ),
    "authorization-no-scheme": Case(
        f"Authorization: {fill(ALNUM, 12)}", (fill(ALNUM, 12),), "Authorization:"
    ),
    "authorization-other-scheme": Case(
        f"Authorization: Digest {fill(ALNUM, 12)}", (fill(ALNUM, 12),), "Authorization header missing"
    ),
    "authorization-wide-gap": Case(
        f"Authorization: Bearer{' ' * 8}{fill(ALNUM, 4)}", (fill(ALNUM, 4),), "Authorization: Bearer"
    ),
    "api-key-header": Case(f"X-Api-Key: {fill(ALNUM, 8)}", (fill(ALNUM, 8),), f"X-Api-Key: {fill(ALNUM, 7)}"),
    "bearer": Case(f"sent bearer {fill(ALNUM, 8)}", (fill(ALNUM, 8),), f"sent bearer {fill(ALNUM, 7)}"),
    "curl-user-quoted": Case(
        f'curl --user "tok-EXAMPLE:{fill(ALNUM, 6)} {fill(ALNUM, 6)}"',
        (fill(ALNUM, 6),),
        "curl --user tok-EXAMPLE",
    ),
    "private-key-no-footer": Case(
        f"{_pem('BEGIN OPENSSH PRIVATE KEY')}{fill(B64, 20)}",
        (fill(B64, 20),),
        _pem("BEGIN OPENSSH PUBLIC KEY"),
    ),
}

ALL = {**CASES, **FORMS}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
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


def _written(anchor: ProjectAnchor, project: Path, home: Path, *lines: str) -> str:
    """The text `StorageLog.write` writes for `lines`, read back."""
    log = create_log(anchor, "storage.log", home=home)
    assert isinstance(log, StorageLog), log
    with log:
        for line in lines:
            log.write(line)
    return (project / ".benchhand" / "logs" / "storage.log").read_text()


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


# The log writer (acceptance 2, 3, 5).


@pytest.mark.parametrize("case_id", sorted(ALL))
def test_a_log_line_keeps_no_credential_and_a_clean_line_is_written_whole(
    case_id: str, anchor: ProjectAnchor, project: Path, home: Path
) -> None:
    case = ALL[case_id]
    written = _written(anchor, project, home, f"before {case.line}", case.clean)
    first, second, end = written.split("\n")
    assert _leaks(case, first) == []
    assert first.startswith("before ") and REDACTED in first
    assert second == escaped(case.clean) and end == ""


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
            f"https://DAPI{fill(HEX, 32)}.example.invalid/p",
            f"https://{REDACTED}.example.invalid/p",
            id="a-form-the-lowered-host-makes",
        ),
        pytest.param(
            f"client_secret={fill(ALNUM, 12)}@example.invalid",
            f"{REDACTED}@example.invalid",
            id="before-an-at",
        ),
        pytest.param(
            f"ghp_{fill(ALNUM, 36)} https://example.invalid/p",
            f"{REDACTED} https://example.invalid/p",
            id="beside-a-url",
        ),
        pytest.param(
            f"token: {fill(ALNUM, 12)} https://someone:tok-EXAMPLE@example.invalid/p",
            f"token: {REDACTED} https://example.invalid/p",
            id="with-url-userinfo",
        ),
        pytest.param("a \ue000 b", f"a {REDACTED} b", id="the-mask-itself"),
    ],
)
def test_credential_rules_add_to_the_url_rules_on_the_original_line(line: str, expected: str) -> None:
    """The union, computed on the line as given: a URL that holds a credential where it would be shown is the
    placeholder, whatever its display would lower-case; a credential the URL rules drop goes either way."""
    assert redacted(line) == expected
    assert "SECRETMARK" not in scrubbed(line)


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
    """The finding holds no planted value; what it shows of the name, if anything, is redacted."""
    assert shown is None or REDACTED in shown, finding
    assert _leaks(case, repr(finding)) == []
    assert _leaks(case, finding.model_dump_json()) == []


@pytest.mark.parametrize("case_id", NAMED)
def test_a_credential_in_a_file_name_reaches_no_refusal_finding(
    case_id: str, anchor: ProjectAnchor, project: Path
) -> None:
    case = ALL[case_id]
    planted = project / ".benchhand" / "logs" / case.line
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.symlink_to(project / "elsewhere")
    root = anchor.root(RootName.logs)
    assert isinstance(root, SafeRoot), root
    with root:
        refused = root.open_file(case.line)
    assert isinstance(refused, PathRefusal), refused
    assert refused.finding.path is not None, refused.finding  # named, and redacted rather than left out
    _assert_shows_none(case, refused.finding, refused.finding.path)


@pytest.mark.parametrize("case_id", NAMED)
def test_a_credential_in_a_state_directory_reaches_no_host_path(
    case_id: str, project: Path, home: Path
) -> None:
    case = ALL[case_id]
    state_dir = home / case.line
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    layout.state_project_file(state_dir).write_text(f"{project.parent}/someone-else\n")
    opening: StateOpening = storage_registry().open(ProjectLayout(project), state_dir, home=home)
    if isinstance(opening.state, StateDatabase):
        opening.state.close()
    assert isinstance(opening.state, StateUnavailable), opening
    (finding,) = opening.findings
    assert finding.code == "state.foreign_project"
    _assert_shows_none(case, finding, finding.host_path)


# Linear work (the scan is no regular expression; each row's work is bounded per character).

WORK_PER_CHAR = 64
"""The most work a row may take per character of a line, whatever the line holds."""


def _adversarial(needle: str, size: int) -> Iterator[str]:
    """Lines that make a naive scan rescan: the needle over and over, bare, after an operator, before a long run
    or a near-miss run, and runs with no needle at all."""
    for unit in (
        needle,
        f"{needle}=",
        f"{needle}: ",
        f"{needle}{'A' * 7} ",
        f"{needle}-{needle}.",
        f"{needle} ",
    ):
        yield (unit * (size // len(unit) + 1))[:size]
    yield needle + "A" * size
    yield "A" * size
    yield "-" * size + "begin"


@pytest.mark.parametrize(
    "index", range(len(rules.RULES)), ids=lambda index: "-".join(rules.RULES[index].ids)[:60]
)
def test_each_rule_takes_linear_work_on_an_adversarial_line(index: int) -> None:
    rule = rules.RULES[index]
    for needle in rule.needles:
        for line in _adversarial(needle, 4096):
            found = rules.find(line, (rule,))
            assert found.work <= WORK_PER_CHAR * len(line), (needle, line[:40], found.work)


def test_the_whole_table_takes_linear_work_and_scales_with_the_line() -> None:
    """The table's work on twice the line is at most about twice its work on the line."""
    unit = "token: A ghp_A AKIA -----BEGIN PRIVATE KEY----- kind: secret data: ey."
    short, long = (unit * 64)[:4096], (unit * 128)[:8192]
    work_short, work_long = rules.find(short).work, rules.find(long).work
    assert work_long <= 2.2 * work_short
    assert work_long <= WORK_PER_CHAR * len(rules.RULES) * len(long)
