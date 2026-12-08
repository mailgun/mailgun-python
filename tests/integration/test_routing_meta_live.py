"""Live meta-tests to intelligently verify URL routing against Mailgun servers."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Generator
from typing import Any

import pytest

from mailgun.client import Client
from mailgun.handlers.error_handler import ApiError


pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (os.environ.get("APIKEY") and os.environ.get("DOMAIN")),
        reason="APIKEY and DOMAIN environment variables are required for live network tests.",
    ),
]


@pytest.fixture(scope="module")
def live_setup() -> Generator[tuple[Client, str, str, str, str], None, None]:
    """Initialize the client with real environment variables and ensure safe teardown."""
    # Use empty string fallback to guarantee 'str' type for Pyright strict mode
    api_key = os.environ.get("APIKEY", "")
    domain = os.environ.get("DOMAIN", "")
    messages_from = os.environ.get("MESSAGES_FROM", "")
    messages_to = os.environ.get("MESSAGES_TO", "")
    validation_address_1 = os.environ.get("VALIDATION_ADDRESS_1", "")

    if not api_key or not domain:
        pytest.skip("APIKEY or DOMAIN environment variables not set.")

    client = Client(auth=("api", api_key))

    yield client, domain, messages_from, messages_to, validation_address_1

    # Teardown: purge the session pool to prevent socket leaks
    client.close()


@pytest.mark.xdist_group("live_meta")
class TestLiveRoutingMeta:
    def test_intelligent_routing_to_mailgun_servers(
        self,
        live_setup: tuple[Client, str, str, str, str],
    ) -> None:
        """Verify that endpoints chain correctly to valid Mailgun HTTP routes."""
        client, domain, messages_from, messages_to, validation_address_1 = live_setup

        test_calls: dict[str, Callable[[], Any]] = {
            "accounts_subaccounts": client.accounts_subaccounts.get,
            "addressvalidate": lambda: client.addressvalidate.get(
                filters={"address": validation_address_1},
            ),
            "alerts_events": client.alerts_events.get,
            "alerts_settings": client.alerts_settings.get,
            "analytics_logs": lambda: client.analytics_logs.create(
                data={"dummy": "data"},
            ),
            "analytics_metrics": lambda: client.analytics_metrics.create(
                data={"dummy": "data"},
            ),
            "analytics_tags_limits": client.analytics_tags_limits.get,
            "bounce_classification": lambda: client.bounce_classification.create(
                data={"list": "test"},
            ),
            "bounces": lambda: client.bounces.get(domain=domain),
            "complaints": lambda: client.complaints.get(domain=domain),
            "dkim": client.dkim.get,
            "domainlist": client.domainlist.get,
            "domains_credentials": lambda: client.domains_credentials.get(
                domain=domain,
            ),
            "events": lambda: client.events.get(domain=domain),
            "inboxready_domains": client.inboxready_domains.get,
            "inspect_analyze": client.inspect_analyze.get,
            "ippools": client.ippools.get,
            "ips": client.ips.get,
            "keys": client.keys.get,
            "lists": client.lists.get,
            "messages": lambda: client.messages.create(
                domain=domain,
                data={"from": messages_from},
            ),
            "mimemessage": lambda: client.mimemessage.create(
                domain=domain,
                data={"to": messages_to},
                files={
                    "message": (
                        "test.mime",
                        (
                            f"From: test@example.com\nTo: {messages_to}\nSubject: Test\n\nMIME Test"
                        ).encode(),
                    ),
                },
            ),
            "preview_tests_clients": client.preview_tests_clients.get,
            "reputationanalytics_snds": client.reputationanalytics_snds.get,
            "routes": client.routes.get,
            "subaccount_ip_pools": lambda: client.subaccount_ip_pools.get(
                subaccountId="test-sub",
            ),
            "tags": lambda: client.tags.get(domain=domain),
            "templates": lambda: client.templates.get(domain=domain),
            "unsubscribes": lambda: client.unsubscribes.get(domain=domain),
            "users": client.users.get,
            "webhooks": lambda: client.webhooks.get(domain=domain),
            "whitelists": lambda: client.whitelists.get(domain=domain),
            "x509_status": lambda: client.x509_status.get(domain=domain),
        }

        # Routes that legitimately 404 without valid params or due to Sandbox limits
        expected_404_routes = frozenset(
            {
                "subaccount_ip_pools",
                "analytics_tags_limits",
                "x509_status",
            },
        )

        routing_crashes = []

        print("\n" + "=" * 80)
        print(f"🚀 STARTING INTELLIGENT LIVE ROUTING TEST (Domain: {domain})")
        print("=" * 80)

        for ep_name, caller in sorted(test_calls.items()):
            try:
                response = caller()
                status = getattr(response, "status_code", "UNKNOWN")
                url = getattr(response, "url", "UNKNOWN_URL")

                if status == 404 and ep_name in expected_404_routes:
                    status_marker = f"✅ HTTP {status} (Expected)"
                elif status == 404:
                    status_marker = f"❌ HTTP {status} (Bad Route?)"
                    routing_crashes.append((ep_name, str(url)))
                else:
                    status_marker = f"✅ HTTP {status}"

                print(f"{status_marker:<20} | {ep_name:<20} -> {url}")
                time.sleep(0.3)

            except ApiError as e:
                if ep_name == "x509_status" and ("500" in str(e) or "404" in str(e)):
                    print(
                        f"✅ HTTP 500 (Expected)  | {ep_name:<20} -> Mailgun Infra Error (No TLS)",
                    )
                else:
                    print(f"⚠️ [SDK ERROR]        | {ep_name:<20} -> {e}")
            except Exception as e:
                print(f"💥 [CRASH]            | {ep_name:<20} -> Python Exception: {e}")
                routing_crashes.append((ep_name, str(e)))

        print("=" * 80)
        assert len(routing_crashes) == 0, (
            f"Python SDK crashed for {len(routing_crashes)} endpoints: {routing_crashes}"
        )
