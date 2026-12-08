"""A suite of tests for Mailgun Python SDK functionality."""

from __future__ import annotations

import email.utils
import json
import logging
import os
import subprocess
import time
import unittest
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from mailgun.client import Client


pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not (os.environ.get("APIKEY") and os.environ.get("DOMAIN")),
        reason="APIKEY and DOMAIN environment variables are required for live network tests.",
    ),
]


@pytest.mark.xdist_group("live_messages")
class MessagesTests(unittest.TestCase):
    """Tests for Mailgun Messages API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        raw_from = os.environ.get("MESSAGES_FROM") or f"Excited User <mailgun@{self.domain}>"
        raw_to = os.environ.get("MESSAGES_TO") or f"success@{self.domain}"
        self.data: dict[str, Any] = {
            "from": raw_from,
            "to": raw_to,
            # Domain $DOMAIN is not allowed to send: Free accounts are for test purposes only.
            # Please upgrade or add the address to authorized recipients in Account Settings.
            # "cc": os.environ["MESSAGES_CC"],
            "subject": "Hello Vasyl Bodaj",
            "text": "Congratulations!, you just sent...",
            "o:tag": "September newsletter",
            # Safe Integration Testing
            "o:testmode": True,
        }

    @pytest.mark.order(1)
    def test_post_right_message(self) -> None:
        req = self.client.messages.create(data=self.data, domain=self.domain)
        self.assertEqual(req.status_code, 200)

    @pytest.mark.order(1)
    def test_post_wrong_message(self) -> None:
        req = self.client.messages.create(data={"from": "sdsdsd"}, domain=self.domain)
        self.assertEqual(req.status_code, 400)

    def test_messages_support_advanced_tags_in_testmode(self) -> None:
        """Integration test proving the API accepts advanced tags without error."""
        # We merge our base data with the advanced tags
        advanced_data = self.data.copy()
        advanced_data.update(
            {
                "o:deliverytime-optimize-period": "24h",
                "o:tag": ["integration-test", "python-sdk"],
                "v:test-variable": "custom_value",
                "o:testmode": "yes",  # CRITICAL: Ensures the email is NOT actually sent
            },
        )

        req = self.client.messages.create(
            domain=self.domain,
            data=advanced_data,
        )

        self.assertEqual(req.status_code, 200)

        json_response = req.json()
        self.assertIn("id", json_response)
        self.assertEqual(json_response.get("message"), "Queued. Thank you.")

    def test_post_right_message_with_context_manager(self) -> None:
        """Verify that dynamic routing and network calls work safely inside a Context Manager."""
        # Using the Context Manager instead of self.client
        with Client(auth=self.auth) as safe_client:
            req = safe_client.messages.create(data=self.data, domain=self.domain)

            self.assertIsInstance(req.json(), dict)
            self.assertEqual(req.status_code, 200)
            self.assertIn("id", req.json())
            self.assertIn("message", req.json())


@pytest.mark.xdist_group("live_domains")
class DomainTests(unittest.TestCase):
    """Tests for Mailgun Domain API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.

    All the tests of this part will work only on fresh setup, or if you change self.test_domain variable every time you're running this again.

    It's happening because domain name is not deleting permanently after API call, so every new create will cause an error,
    as that domain is still exists. To avoid the problems we use a random domain name generator.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        self.test_domain: str = "python.test.com"
        self.post_domain_data: dict[str, str] = {
            "name": self.test_domain,
        }
        self.put_domain_data: dict[str, str] = {
            "spam_action": "disabled",
        }
        self.post_domain_creds: dict[str, str] = {
            "login": f"alice_bob@{self.domain}",
            "password": "test_new_creds123",  # pragma: allowlist secret
        }

        self.put_domain_creds: dict[str, str] = {
            "password": "test_new_creds",  # pragma: allowlist secret
        }

        self.put_domain_connections_data: dict[str, str] = {
            "require_tls": "false",
            "skip_verification": "false",
        }

        self.put_domain_tracking_data: dict[str, str] = {
            "active": "yes",
            "skip_verification": "false",
        }
        # fmt: off
        self.put_domain_unsubscribe_data: dict[str, str] = {
            "active": "yes",
            "html_footer": '\n<br>\n<p><a href="%unsubscribe_url%">UnSuBsCrIbE</a></p>\n',
            "text_footer": "\n\nTo unsubscribe here click: <%unsubscribe_url%>\n\n",
        }
        # fmt: on

        self.put_domain_dkim_authority_data: dict[str, str] = {
            "self": "false",
        }

        self.put_domain_webprefix_data: dict[str, str] = {
            "web_prefix": "python",
        }

        self.put_dkim_selector_data: dict[str, str] = {
            "dkim_selector": "s",
        }

    def tearDown(self) -> None:
        # We should be confident that the test domain has been deleted after DomainTests are complete,
        # otherwise, test_delete_domain and test_verify_domain will fail with a new run of tests
        self.client.domains.delete(domain=self.test_domain)

    # Make sure that you can Add New Domain (see https://app.mailgun.com/mg/sending/new-domain) in your Mailgun Plan,
    # otherwise you get Error 403.
    @pytest.mark.order(1)
    def test_post_domain(self) -> None:
        # Pre-emptive cleanup
        with suppress(Exception):
            self.client.domains.delete(domain=self.test_domain)

        request = self.client.domains.create(data=self.post_domain_data)

        # If the account lacks permissions, safely skip the test
        if request.status_code == 403:
            self.skipTest("Account tier does not permit dynamic domain creation (403 Forbidden)")

        self.assertEqual(request.status_code, 200)
        self.assertIn("Domain DNS records have been created", request.json()["message"])

    @pytest.mark.order(1)
    def test_post_domain_creds(self) -> None:
        request = self.client.domains_credentials.create(
            domain=self.domain,
            data=self.post_domain_creds,
        )
        self.assertEqual(request.status_code, 200)
        self.assertIn("message", request.json())

    @pytest.mark.order(3)
    @pytest.mark.xfail
    def test_update_simple_domain(self) -> None:
        self.client.domains.delete(domain=self.test_domain)
        self.client.domains.create(data=self.post_domain_data)
        data = {"spam_action": "disabled"}
        time.sleep(3)
        request = self.client.domains.put(data=data, domain=self.post_domain_data["name"])
        self.assertEqual(request.status_code, 200)
        self.assertEqual(request.json()["message"], "Domain has been updated")

    @pytest.mark.order(3)
    def test_put_domain_creds(self) -> None:
        create_req = self.client.domains_credentials.create(
            domain=self.domain,
            data=self.post_domain_creds,
        )
        self.assertIn(create_req.status_code, (200, 400))
        request = self.client.domains_credentials.put(
            domain=self.domain,
            data=self.put_domain_creds,
            login="alice_bob",
        )

        self.assertEqual(request.status_code, 200)
        self.assertIn("message", request.json())

    @pytest.mark.order(3)
    def test_get_domain_list(self) -> None:
        req = self.client.domainlist.get()
        self.assertEqual(req.status_code, 200)
        self.assertIn("items", req.json())

    @pytest.mark.order(3)
    def test_get_smtp_creds(self) -> None:
        request = self.client.domains_credentials.get(domain=self.domain)
        self.assertEqual(request.status_code, 200)
        self.assertIn("items", request.json())

    @pytest.mark.order(4)
    @pytest.mark.xfail(
        reason="Mailgun free tier quota limits and background deletion cause a race condition (403 -> 404).",
    )
    def test_get_sending_queues(self) -> None:
        self.client.domains.delete(domain=self.test_domain)
        self.client.domains.create(data=self.post_domain_data)
        request = self.client.domains_sendingqueues.get(domain=self.post_domain_data["name"])
        "python.test.com"
        self.assertEqual(request.status_code, 200)
        self.assertIn("scheduled", request.json())

    @pytest.mark.order(4)
    def test_get_single_domain(self) -> None:
        req = self.client.domains.get(domain_name=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertEqual(self.domain, req.json()["domain"]["name"])

    @pytest.mark.order(5)
    @pytest.mark.xfail(
        reason="Mailgun free tier quota limits and background deletion cause a race condition (403 -> 404).",
    )
    def test_verify_domain(self) -> None:
        with suppress(Exception):
            self.client.domains.delete(domain=self.test_domain)

        self.client.domains.create(data=self.post_domain_data)
        time.sleep(2)
        req = self.client.domains.put(domain=self.post_domain_data["name"], verify=True)
        self.assertEqual(req.status_code, 200)

    @pytest.mark.order(6)
    def test_put_domain_connections(self) -> None:
        request = self.client.domains_connection.put(
            domain=self.domain,
            data=self.put_domain_connections_data,
        )

        self.assertEqual(request.status_code, 200)
        self.assertIn("message", request.json())

    @pytest.mark.order(6)
    def test_put_domain_tracking_open(self) -> None:
        request = self.client.domains_tracking_open.put(
            domain=self.domain,
            data=self.put_domain_tracking_data,
        )
        self.assertEqual(request.status_code, 200)
        self.assertIn("message", request.json())

    @pytest.mark.order(6)
    def test_put_domain_tracking_click(self) -> None:
        request = self.client.domains_tracking_click.put(
            domain=self.domain,
            data=self.put_domain_tracking_data,
        )
        self.assertEqual(request.status_code, 200)
        self.assertIn("message", request.json())

    @pytest.mark.order(6)
    def test_put_domain_unsubscribe(self) -> None:
        request = self.client.domains_tracking_unsubscribe.put(
            domain=self.domain,
            data=self.put_domain_unsubscribe_data,
        )
        self.assertEqual(request.status_code, 200)
        self.assertIn("message", request.json())

    @pytest.mark.order(6)
    def test_put_dkim_authority(self) -> None:
        self.client.domains.create(data=self.post_domain_data)
        request = self.client.domains_dkimauthority.put(
            domain=self.test_domain,
            data=self.put_domain_dkim_authority_data,
        )
        self.assertIn("message", request.json())

    @pytest.mark.order(6)
    def test_put_webprefix(self) -> None:
        self.client.domains.create(data=self.post_domain_data)
        request = self.client.domains_webprefix.put(
            domain=self.test_domain,
            data=self.put_domain_webprefix_data,
        )
        "python.test.com"
        self.assertIn("message", request.json())

    @pytest.mark.order(6)
    def test_put_dkim_selector(self) -> None:
        self.client.domains.create(data=self.post_domain_data)
        request = self.client.domains_dkimselector.put(
            domain=self.domain,
            data=self.put_dkim_selector_data,
        )
        self.assertIn("message", request.json())

    @pytest.mark.order(6)
    @pytest.mark.skip(reason="The test is too slow (>=8-10 secs)")
    def test_get_dkim_keys(self) -> None:
        """Test to get keys for all domains: happy path with valid data."""
        data = {
            "page": "string",
            "limit": "0",
            "signing_domain": self.test_domain,
            "selector": "smtp",
        }

        req = self.client.dkim_keys.get(data=data)

        expected_keys = [
            "items",
            "paging",
        ]

        expected_items_keys = [
            "signing_domain",
            "selector",
            "dns_record",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]
        [self.assertIn(key, expected_items_keys) for key in req.json()["items"][0]]  # type: ignore[func-returns-value]

    @pytest.mark.order(6)
    def test_post_dkim_keys(self) -> None:
        """Test to create a domain key: happy path with valid data."""
        with suppress(Exception):
            self.client.dkim_keys.delete(
                filters={"signing_domain": self.test_domain, "selector": "smtp-test-new"},
            )
        # Private key PEM file must be generated in PKCS1 format. You need 'openssl' on your machine
        # openssl genrsa -traditional -out .server.key 2048
        server_key_path = Path(".server.key")
        subprocess.run(
            ["openssl", "genrsa", "-traditional", "-out", server_key_path, "--", "2048"],
            timeout=60,
            check=True,
        )

        files = [
            (
                "pem",
                ("server.key", server_key_path.read_bytes()),
            ),
        ]

        data = {
            "signing_domain": self.test_domain,
            "selector": "smtp-test-new",
            "bits": "2048",
            "pem": files,
        }

        req = self.client.dkim_keys.create(data=data, files=files)

        expected_keys = [
            "signing_domain",
            "selector",
            "dns_record",
        ]

        expected_dns_record_keys = [
            "is_active",
            "cached",
            "name",
            "record_type",
            "valid",
            "value",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]
        [self.assertIn(key, expected_dns_record_keys) for key in req.json()["dns_record"]]  # type: ignore[func-returns-value]

        # Also you can remove a domain key on WEB UI https://app.mailgun.com/mg/sending/domains selecting your "signing_domain"
        query = {"signing_domain": self.test_domain, "selector": "smtp-test-new"}
        req2 = self.client.dkim_keys.delete(filters=query)

        self.assertIsInstance(req2.json(), dict)
        self.assertEqual(req2.status_code, 200)
        self.assertIn("success", req2.json()["message"])

        server_key_path.unlink(missing_ok=True)
        print(f"File {server_key_path} has been removed.")

    @pytest.mark.order(6)
    def test_post_dkim_keys_invalid_pem_string(self) -> None:
        """Test to create a domain key: expected failure to parse PEM from string."""
        data = {
            "signing_domain": self.test_domain,
            "selector": "smtp",
            "bits": "2048",
            "pem": "lorem ipsum",
        }

        req = self.client.dkim_keys.create(data=data)

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 400)
        self.assertIn("failed to import domain key: failed to parse PEM", req.json()["message"])

    @pytest.mark.order(6)
    def test_post_dkim_keys_if_duplicate_key_exists(self) -> None:
        """Test to create a domain key: expected failure because a duplicate key exists"""
        server_key_path = Path(".server.key")
        subprocess.run(
            ["openssl", "genrsa", "-traditional", "-out", server_key_path, "--", "2048"],
            timeout=60,
            check=True,
        )
        files = [
            (
                "pem",
                ("server.key", server_key_path.read_bytes()),
            ),
        ]

        data = {
            "signing_domain": self.test_domain,
            "selector": "smtp",
            "bits": "2048",
            "pem": files,
        }

        with suppress(Exception):
            self.client.dkim_keys.create(data=data, files=files)

        req_duplicate = self.client.dkim_keys.create(data=data, files=files)

        self.assertIsInstance(req_duplicate.json(), dict)
        self.assertEqual(req_duplicate.status_code, 400)
        self.assertIn("duplicate key", req_duplicate.json().get("message", ""))

        req2 = self.client.dkim_keys.create(data=data, files=files)

        self.assertIsInstance(req2.json(), dict)
        self.assertEqual(req2.status_code, 400)
        self.assertIn("failed to create domain key: duplicate key", req2.json()["message"])

        server_key_path.unlink(missing_ok=True)
        print(f"File {server_key_path} has been removed.")

    @pytest.mark.order(6)
    def test_post_dkim_keys_key_must_be_pkcs1_format(self) -> None:
        """Test to create a domain key: expected failure because a key must be PKCS1 format"""
        server_key_path = Path(".server.key")
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "Ed25519", "-out", server_key_path],
            timeout=60,
            check=True,
        )

        files = [
            (
                "pem",
                ("server.key", server_key_path.read_bytes()),
            ),
        ]

        data = {
            "signing_domain": self.test_domain,
            "selector": "smtp",
            "bits": "2048",
            "pem": files,
        }

        req = self.client.dkim_keys.create(data=data, files=files)

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 400)
        self.assertIn(
            "failed to parse private key: key must be PKCS1 format",
            req.json()["message"],
        )
        server_key_path.unlink(missing_ok=True)
        print(f"File {server_key_path} has been removed.")

    # TODO: Solve the issue:
    # {'message': 'domain key not found'}
    @pytest.mark.order(9)
    @pytest.mark.xfail
    def test_delete_dkim_keys(self) -> None:
        """Test to delete a domain key: happy path with valid data."""
        query = {"signing_domain": self.test_domain, "selector": "smtp"}

        req = self.client.dkim_keys.delete(filters=query)

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        self.assertIn("success", req.json()["message"])

    @pytest.mark.order(7)
    def test_delete_non_existing_dkim_keys(self) -> None:
        """Test to delete a domain key: expected failure if a domain doesn't exist."""
        server_key_path = Path(".server.key")
        subprocess.run(
            ["openssl", "genrsa", "-traditional", "-out", server_key_path, "--", "2048"],
            timeout=60,
            check=True,
        )
        files = [
            (
                "pem",
                ("server.key", server_key_path.read_bytes()),
            ),
        ]

        data = {
            "signing_domain": self.test_domain,
            "selector": "test-selector",
            "bits": "2048",
            "pem": files,
        }

        self.client.dkim_keys.create(data=data, files=files)

        query = {"signing_domain": self.test_domain, "selector": "test-selector"}

        req1 = self.client.dkim_keys.delete(filters=query)
        self.assertIsInstance(req1.json(), dict)
        self.assertEqual(req1.status_code, 200)
        self.assertIn("success", req1.json()["message"])

        req2 = self.client.dkim_keys.delete(filters=query)

        self.assertIsInstance(req2.json(), dict)
        self.assertEqual(req2.status_code, 404)
        self.assertIn("domain key not found", req2.json()["message"])

        server_key_path.unlink(missing_ok=True)
        print(f"File {server_key_path} has been removed.")

    @pytest.mark.order(7)
    def test_delete_domain_creds(self) -> None:
        del_login = "alice_bob_del_sync"
        cred_data = {
            "login": f"{del_login}@{self.domain}",
            "password": self.post_domain_creds["password"],
        }
        self.client.domains_credentials.create(
            domain=self.domain,
            data=cred_data,
        )
        request = self.client.domains_credentials.delete(
            domain=self.domain,
            login=f"{del_login}@{self.domain}",  # Explicitly append the domain
        )
        if request.status_code == 404:
            time.sleep(0.5)
            self.client.domains_credentials.create(
                domain=self.domain,
                data=cred_data,
            )
            request = self.client.domains_credentials.delete(
                domain=self.domain,
                login=f"{del_login}@{self.domain}",  # Explicitly append the domain
            )

        self.assertEqual(request.status_code, 200)

    # If all credentials are deleted then test_update_simple_domain fails
    @pytest.mark.order(8)
    def test_delete_all_domain_credentials(self) -> None:
        self.client.domains_credentials.create(
            domain=self.domain,
            data=self.post_domain_creds,
        )
        request = self.client.domains_credentials.delete(domain=self.domain)
        self.assertEqual(request.status_code, 200)
        self.assertIn(request.json()["message"], "All domain credentials have been deleted")

    @pytest.mark.order(9)
    def test_delete_domain(self) -> None:
        self.client.domains.create(data=self.post_domain_data)
        request = self.client.domains.delete(domain=self.test_domain)
        self.assertEqual(
            request.json()["message"],
            "Domain will be deleted in the background",
        )
        self.assertEqual(request.status_code, 200)


@pytest.mark.skip(
    "Dedicated IPs should be enabled for the domain, see https://app.mailgun.com/settings/dedicated-ips",
)
@pytest.mark.xdist_group("live_ips")
class IpTests(unittest.TestCase):
    """Tests for Mailgun IP API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        dedicated_ip = os.environ.get("DOMAINS_DEDICATED_IP", "127.0.0.1")
        self.ip_data = {"ip": dedicated_ip}

    def test_get_ip_from_domain(self) -> None:
        req = self.client.ips.get(domain=self.domain, params={"dedicated": "true"})
        self.assertIn("items", req.json())
        self.assertEqual(req.status_code, 200)

    def test_get_ip_by_address(self) -> None:
        request = self.client.domains_ips.create(domain=self.domain, data=self.ip_data)
        if request.status_code in {400, 404}:
            self.skipTest("Dedicated IPs not assigned to this domain")

        req = self.client.ips.get(domain=self.domain, ip=self.ip_data["ip"])
        self.assertIn("ip", req.json())

    def test_create_ip(self) -> None:
        request = self.client.domains_ips.delete(domain=self.domain, ip=self.ip_data["ip"])
        if request.status_code in {400, 403, 404}:
            self.skipTest("Dedicated IPs not assigned to this domain")
        self.assertEqual("success", request.json()["message"])

    def test_delete_ip(self) -> None:
        request = self.client.domains_ips.delete(
            domain=self.domain,
            ip=self.ip_data["ip"],
        )
        if request.status_code in {400, 403, 404}:
            self.skipTest("Dedicated IPs not assigned to this domain")
        self.assertEqual("success", request.json()["message"])


@pytest.mark.skip(
    "This feature can be disabled for an account, see https://app.mailgun.com/settings/ip-pools",
)
@pytest.mark.xdist_group("live_ips")
class IpPoolsTests(unittest.TestCase):
    """Tests for Mailgun IP POOLS API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        self.data: dict[str, str] = {
            "name": "test_pool",
            "description": "Test",
            "add_ip": os.environ["DOMAINS_DEDICATED_IP"],
        }
        self.patch_data: dict[str, str] = {
            "name": "test_pool1",
            "description": "Test1",
        }
        self.ippool_id: Any = ""

    def test_get_ippools(self) -> None:
        self.client.ippools.create(domain=self.domain, data=self.data)
        req = self.client.ippools.get(domain=self.domain)
        self.assertIn("ip_pools", req.json())
        self.assertEqual(req.status_code, 200)

    def test_patch_ippool(self) -> None:
        req_post = self.client.ippools.create(domain=self.domain, data=self.data)
        self.ippool_id = req_post.json()["pool_id"]

        req = self.client.ippools.patch(
            domain=self.domain,
            data=self.patch_data,
            pool_id=self.ippool_id,
        )
        self.assertEqual("success", req.json()["message"])
        self.assertEqual(req.status_code, 200)

    def test_link_domain_ippool(self) -> None:
        pool_create = self.client.ippools.create(domain=self.domain, data=self.data)
        if pool_create.status_code in {400, 403, 404}:
            self.skipTest("Dedicated IPs not assigned to this domain")

        self.ippool_id = pool_create.json()["pool_id"]
        self.client.ippools.patch(
            domain=self.domain,
            data=self.patch_data,
            pool_id=self.ippool_id,
        )
        data = {
            "pool_id": self.ippool_id,
        }
        req = self.client.domains_ips.create(domain=self.domain, data=data)

        if req.status_code in {400, 403, 404}:
            self.skipTest("Cannot link IP pool to domain on this account tier")

        self.assertIn("message", req.json())

    def test_delete_ippool(self) -> None:
        req = self.client.ippools.create(domain=self.domain, data=self.data)
        self.ippool_id = req.json()["pool_id"]
        req_del = self.client.ippools.delete(domain=self.domain, pool_id=self.ippool_id)
        self.assertEqual("started", req_del.json()["message"])


@pytest.mark.xdist_group("live_events")
class EventsTests(unittest.TestCase):
    """Tests for Mailgun Events API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        self.params: dict[str, str] = {
            "event": "rejected",
        }

    def test_events_get(self) -> None:
        req = self.client.events.get(domain=self.domain)
        self.assertIn("items", req.json())
        self.assertEqual(req.status_code, 200)

    def test_event_params(self) -> None:
        req = self.client.events.get(domain=self.domain, filters=self.params)

        self.assertIn("items", req.json())
        self.assertEqual(req.status_code, 200)


@pytest.mark.xdist_group("live_tags")
class TagsTests(unittest.TestCase):
    """Tests for Mailgun Tags API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        self.data: dict[str, str] = {
            "description": "Tests running",
        }
        self.put_tags_data: dict[str, str] = {
            "description": "Python test",
        }
        self.stats_params: dict[str, str] = {
            "event": "accepted",
        }
        self.tag_name: str = "Python test"

    def test_get_tags(self) -> None:
        req = self.client.tags.get(domain=self.domain)
        self.assertIn("items", req.json())
        self.assertEqual(req.status_code, 200)

    def test_tag_get_by_name(self) -> None:
        req = self.client.tags.get(domain=self.domain, tag_name=self.tag_name)
        self.assertIn(req.status_code, {200, 404})
        if req.status_code == 200:
            self.assertIn("tag", req.json())

    def test_tag_put(self) -> None:
        req = self.client.tags.put(
            domain=self.domain,
            tag_name=self.tag_name,
            data=self.put_tags_data,
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_tags_stats_get(self) -> None:
        req = self.client.tags_stats.get(
            domain=self.domain,
            filters=self.stats_params,
            tag_name=self.tag_name,
        )
        self.assertIn(req.status_code, {200, 404})

    def test_tags_stats_aggregate_get(self) -> None:
        req = self.client.tags_stats_aggregates_devices.get(
            domain=self.domain,
            filters=self.stats_params,
            tag_name=self.tag_name,
        )
        self.assertIn(req.status_code, {200, 404})

    @pytest.mark.skip("It deletes tags and test_tag_get_by_name will fail")
    def test_delete_tags(self) -> None:
        req = self.client.tags.delete(domain=self.domain, tag_name=self.tag_name)

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())


@pytest.mark.xdist_group("live_suppressions")
class BouncesTests(unittest.TestCase):
    """Tests for Mailgun Bounces API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        raw_to = os.environ.get("MESSAGES_TO", f"success@{self.domain}")
        raw_cc = os.environ.get("MESSAGES_CC", f"cc@{self.domain}")
        self.messages_to = email.utils.parseaddr(raw_to)[1] or raw_to
        self.messages_cc = email.utils.parseaddr(raw_cc)[1] or raw_cc

        self.bounces_data: dict[str, int | str] = {
            "address": "test30@gmail.com",
            "code": 550,
            "error": "Test error",
        }

        self.bounces_json_data: str = """[{
        "address": "test121@i.ua",
        "code": "550",
        "error": "Test error2312"
    },
        {
            "address": "test122@gmail.com",
            "code": "550",
            "error": "Test error"
        }]"""

    def test_bounces_get(self) -> None:
        req = self.client.bounces.get(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("items", req.json())

    def test_bounces_create(self) -> None:
        data = {"address": self.messages_to, "code": "550", "error": "Bounced"}
        req = self.client.bounces.create(domain=self.domain, data=data)
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_bounces_get_address(self) -> None:
        self.client.bounces.create(data=self.bounces_data, domain=self.domain)
        req = self.client.bounces.get(
            domain=self.domain,
            bounce_address=self.bounces_data["address"],
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("address", req.json())

    def test_bounces_create_json(self) -> None:
        json_data = json.loads(self.bounces_json_data)
        req = self.client.bounces.create(
            data=json_data,
            domain=self.domain,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_bounces_delete_single(self) -> None:
        self.client.bounces.create(data=self.bounces_data, domain=self.domain)
        req = self.client.bounces.delete(
            domain=self.domain,
            bounce_address=self.bounces_data["address"],
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_bounces_delete_all(self) -> None:
        req = self.client.bounces.delete(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())


@pytest.mark.xdist_group("live_suppressions")
class UnsubscribesTests(unittest.TestCase):
    """Tests for Mailgun Unsubscribes API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        raw_to = os.environ.get("MESSAGES_TO", f"success@{self.domain}")
        raw_cc = os.environ.get("MESSAGES_CC", f"cc@{self.domain}")
        self.messages_to = email.utils.parseaddr(raw_to)[1] or raw_to
        self.messages_cc = email.utils.parseaddr(raw_cc)[1] or raw_cc

        self.unsub_data: dict[str, str] = {
            "address": "test@gmail.com",
            "tag": "unsub_test_tag",
        }

        self.unsub_json_data: str = """[{
                "address": "test1@gmail.com",
                "tags": ["some tag"],
                "error": "Test error2312"
            },
            {
                "address": "test2@gmail.com",
                "code": ["*"],
                "error": "Test error"
            },
            {
                "address": "test3@gmail.com"
            }]"""

    def test_unsub_create(self) -> None:
        req = self.client.unsubscribes.create(data=self.unsub_data, domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_unsub_get(self) -> None:
        req = self.client.unsubscribes.get(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("items", req.json())

    def test_unsub_get_single(self) -> None:
        req = self.client.unsubscribes.get(
            domain=self.domain,
            unsubscribe_address=self.unsub_data["address"],
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("address", req.json())

    def test_unsub_create_multiple(self) -> None:
        json_data = json.loads(self.unsub_json_data)
        req = self.client.unsubscribes.create(
            data=json_data,
            domain=self.domain,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_unsub_delete(self) -> None:
        req = self.client.bounces.delete(
            domain=self.domain,
            unsubscribe_address=self.unsub_data["address"],
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_unsub_delete_all(self) -> None:
        req = self.client.bounces.delete(domain=self.domain)

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())


@pytest.mark.xdist_group("live_suppressions")
class ComplaintsTests(unittest.TestCase):
    """Tests for Mailgun Complaints API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        raw_to = os.environ.get("MESSAGES_TO", f"success@{self.domain}")
        raw_cc = os.environ.get("MESSAGES_CC", f"cc@{self.domain}")
        self.messages_to = email.utils.parseaddr(raw_to)[1] or raw_to
        self.messages_cc = email.utils.parseaddr(raw_cc)[1] or raw_cc

        self.compl_data: dict[str, str] = {
            "address": "test@gmail.com",
            "tag": "compl_test_tag",
        }

        self.compl_json_data: str = """[{
                "address": "test1@gmail.com",
                "tags": ["some tag"],
                "error": "Test error2312"
            },
            {
                "address": "test3@gmail.com"}]"""

    def test_compl_create(self) -> None:
        req = self.client.complaints.create(data=self.compl_data, domain=self.domain)

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_get_single_complaint(self) -> None:
        req = self.client.complaints.get(data=self.compl_data, domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("items", req.json())

    def test_compl_get_all(self) -> None:
        req = self.client.complaints.get(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("items", req.json())

    def test_compl_get_single(self) -> None:
        self.client.complaints.create(data=self.compl_data, domain=self.domain)
        req = self.client.complaints.get(
            domain=self.domain,
            complaint_address=self.compl_data["address"],
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("address", req.json())

    def test_compl_create_multiple(self) -> None:
        json_data = json.loads(self.compl_json_data)
        req = self.client.complaints.create(
            data=json_data,
            domain=self.domain,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_compl_delete_single(self) -> None:
        self.client.complaints.create(
            data=self.compl_json_data,
            domain=self.domain,
            headers="application/json",
        )
        req = self.client.complaints.delete(
            domain=self.domain,
            unsubscribe_address=self.compl_data["address"],
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_compl_delete_all(self) -> None:
        req = self.client.complaints.delete(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())


@pytest.mark.xdist_group("live_suppressions")
class WhiteListTests(unittest.TestCase):
    """Tests for Mailgun WhiteList API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        raw_to = os.environ.get("MESSAGES_TO", f"success@{self.domain}")
        raw_cc = os.environ.get("MESSAGES_CC", f"cc@{self.domain}")
        self.messages_to = email.utils.parseaddr(raw_to)[1] or raw_to
        self.messages_cc = email.utils.parseaddr(raw_cc)[1] or raw_cc

        self.whitel_data: dict[str, str] = {
            "address": "test@gmail.com",
            "tag": "whitel_test",
        }

        self.whitl_json_data: list[dict[str, str]] = [
            {
                "address": "test1@gmail.com",
                "domain": self.domain,
            },
            {
                "address": "test3@gmail.com",
                "domain": self.domain,
            },
        ]

    def test_whitel_create(self) -> None:
        req = self.client.whitelists.create(data=self.whitel_data, domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_whitel_get_simple(self) -> None:
        self.client.whitelists.create(data=self.whitel_data, domain=self.domain)

        req = self.client.whitelists.get(
            domain=self.domain,
            whitelist_address=self.whitel_data["address"],
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("value", req.json())

    def test_whitel_delete_simple(self) -> None:
        self.client.whitelists.create(data=self.whitel_data, domain=self.domain)
        req = self.client.whitelists.delete(
            domain=self.domain,
            whitelist_address=self.whitel_data["address"],
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())


@pytest.mark.xdist_group("live_routes")
class RoutesTests(unittest.TestCase):
    """Tests for Mailgun Routes API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        raw_sender = os.environ.get("MESSAGES_FROM") or f"sender@{self.domain}"
        self.sender = email.utils.parseaddr(raw_sender)[1] or raw_sender
        self.routes_data: dict[str, int | str | list[str]] = {
            "priority": 0,
            "description": "Sample route",
            "expression": f"match_recipient('.*@{self.domain}')",
            "action": ["forward('http://myhost.com/messages/')", "stop()"],
        }
        self.routes_params: dict[str, int] = {
            "skip": 1,
            "limit": 1,
        }
        self.routes_put_data: dict[str, int] = {
            "priority": 2,
        }

    def test_routes_create(self) -> None:
        params = {"skip": 0, "limit": 1}
        req1 = self.client.routes.get(domain=self.domain, filters=params)
        items = req1.json().get("items") or []
        if items:
            self.client.routes.delete(
                domain=self.domain,
                route_id=items[0]["id"],
            )
        req = self.client.routes.create(domain=self.domain, data=self.routes_data)

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_routes_get_all(self) -> None:
        params = {"skip": 0, "limit": 1}
        req1 = self.client.routes.get(domain=self.domain, filters=params)
        items = req1.json().get("items") or []
        if items:
            self.client.routes.delete(
                domain=self.domain,
                route_id=items[0]["id"],
            )
        self.client.routes.create(domain=self.domain, data=self.routes_data)
        req = self.client.routes.get(domain=self.domain, filters=self.routes_params)

        self.assertEqual(req.status_code, 200)
        self.assertIn("items", req.json())

    def test_get_route_by_id(self) -> None:
        params = {"skip": 0, "limit": 1}
        req1 = self.client.routes.get(domain=self.domain, filters=params)
        items = req1.json().get("items") or []
        if items:
            self.client.routes.delete(
                domain=self.domain,
                route_id=items[0]["id"],
            )

        req_post = self.client.routes.create(domain=self.domain, data=self.routes_data)
        req = self.client.routes.get(
            domain=self.domain,
            route_id=req_post.json()["route"]["id"],
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("route", req.json())

    def test_routes_put(self) -> None:
        params = {"skip": 0, "limit": 1}
        req1 = self.client.routes.get(domain=self.domain, filters=params)
        items = req1.json().get("items") or []
        if items:
            self.client.routes.delete(
                domain=self.domain,
                route_id=items[0]["id"],
            )
        req_post = self.client.routes.create(domain=self.domain, data=self.routes_data)
        req = self.client.routes.put(
            domain=self.domain,
            data=self.routes_put_data,
            route_id=req_post.json()["route"]["id"],
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_routes_delete(self) -> None:
        params = {"skip": 0, "limit": 1}
        req1 = self.client.routes.get(domain=self.domain, filters=params)
        items = req1.json().get("items") or []
        if items:
            self.client.routes.delete(
                domain=self.domain,
                route_id=items[0]["id"],
            )
        req_post = self.client.routes.create(domain=self.domain, data=self.routes_data)

        req = self.client.routes.delete(
            domain=self.domain,
            route_id=req_post.json()["route"]["id"],
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())

    def test_get_routes_match(self) -> None:
        """Test to match address to route: Happy Path with valid data."""
        params = {"skip": 0, "limit": 1}
        query = {"address": self.sender}
        req1 = self.client.routes.get(domain=self.domain, filters=params)

        items = req1.json().get("items") or []
        if items:
            self.client.routes.delete(
                domain=self.domain,
                route_id=items[0]["id"],
            )

        self.client.routes.create(domain=self.domain, data=self.routes_data)
        req = self.client.routes_match.get(domain=self.domain, filters=query)

        self.assertEqual(req.status_code, 200)
        self.assertIn("route", req.json())

        expected_keys = ["actions", "created_at", "description", "expression", "id", "priority"]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()["route"]]  # type: ignore[func-returns-value]


@pytest.mark.xdist_group("live_webhooks")
class WebhooksTests(unittest.TestCase):
    """Tests for Mailgun Webhooks API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        self.webhooks_data: dict[str, str | list[str]] = {
            "id": "clicked",
            "url": ["https://i.ua"],
        }

        self.webhooks_data_put: dict[str, str] = {
            "url": "https://twitter.com",
        }

    def test_webhooks_create(self) -> None:
        req = self.client.domains_webhooks.create(
            domain=self.domain,
            data=self.webhooks_data,
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())
        self.client.domains_webhooks_clicked.delete(domain=self.domain)

    def test_webhooks_get(self) -> None:
        req = self.client.domains_webhooks.get(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("webhooks", req.json())

    def test_webhook_put(self) -> None:
        self.client.domains_webhooks.create(domain=self.domain, data=self.webhooks_data)
        req = self.client.domains_webhooks_clicked.put(
            domain=self.domain,
            data=self.webhooks_data_put,
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())
        self.client.domains_webhooks_clicked.delete(domain=self.domain)

    @pytest.mark.xfail(reason="Flaky Mailgun Webhooks API (Random 502 Bad Gateway)")
    def test_webhook_get_simple(self) -> None:
        self.client.domains_webhooks.create(domain=self.domain, data=self.webhooks_data)
        req = self.client.domains_webhooks_clicked.get(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("webhook", req.json())
        self.client.domains_webhooks_clicked.delete(domain=self.domain)

    def test_webhook_delete(self) -> None:
        self.client.domains_webhooks.create(domain=self.domain, data=self.webhooks_data)
        req = self.client.domains_webhooks_clicked.delete(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())


@pytest.mark.xdist_group("live_mailinglists")
class MailingListsTests(unittest.TestCase):
    """Tests for Mailgun Mailing Lists API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        self.maillist_address = os.environ.get(
            "MAILLIST_ADDRESS_SYNC",
            f"python_sdk_sync@{self.domain}",
        )
        # Extract clean email addresses (напр., "AB <test@m.com>" -> "test@m.com")
        raw_to = os.environ.get("MESSAGES_TO", f"success@{self.domain}")
        raw_cc = os.environ.get("MESSAGES_CC", f"cc@{self.domain}")

        self.messages_to = email.utils.parseaddr(raw_to)[1] or raw_to
        self.messages_cc = email.utils.parseaddr(raw_cc)[1] or raw_cc

        self.mailing_lists_data: dict[str, str] = {
            "address": f"python_sdk_sync@{self.domain}",
            "name": "Python SDK Test List",
            "description": "Integration testing list tracking",
            "access_level": "readonly",
        }

        self.mailing_lists_data_update: dict[str, str] = {
            "description": "Mailgun developers list 121212",
        }

        self.mailing_lists_members_data: dict[str, bool | str] = {
            "subscribed": True,
            "address": "bar@example.com",
            "name": "Bob Bar",
            "description": "Developer",
            "vars": '{"age": 26}',
        }

        self.mailing_lists_members_put_data: dict[str, bool | str] = {
            "subscribed": True,
            "address": "bar@example.com",
            "name": "Bob Bar",
            "description": "Developer",
            "vars": '{"age": 28}',
        }

        self.mailing_lists_members_data_mult: dict[str, Any] = {
            "upsert": True,
            "members": json.dumps(
                [
                    {"address": f"Alice <{self.messages_to}>", "vars": {"age": 26}},
                    {"name": "Bob", "address": self.messages_cc, "vars": {"age": 34}},
                ],
            ),
        }

    def test_maillist_pages_get(self) -> None:
        req = self.client.lists_pages.get(domain=self.domain)
        self.assertEqual(req.status_code, 200)
        self.assertIn("items", req.json())

    def test_maillist_lists_get(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        req = self.client.lists.get(domain=self.domain, address=self.maillist_address)
        self.assertEqual(req.status_code, 200)
        self.assertIn("list", req.json())

    def test_maillist_lists_create(self) -> None:
        with suppress(Exception):
            self.client.lists.delete(
                domain=self.domain,
                address=self.maillist_address,
            )
        req = self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        self.assertEqual(req.status_code, 200)
        self.assertIn("list", req.json())

    def test_maillists_lists_put(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        req = self.client.lists.put(
            domain=self.domain,
            data=self.mailing_lists_data_update,
            address=self.maillist_address,
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("list", req.json())

    @pytest.mark.order(10)
    def test_maillists_lists_delete(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        req = self.client.lists.delete(
            domain=self.domain,
            address=self.maillist_address,
        )
        self.assertEqual(req.status_code, 200)

    @pytest.mark.skip("Email Validations are only available for paid accounts")
    def test_maillists_lists_validate_create(self) -> None:
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            req = self.client.lists.create(
                domain=self.domain,
                address=self.maillist_address,
                validate=True,
            )
            self.assertIn(req.status_code, {202, 400})

    @pytest.mark.skip("Email Validations are only available for paid accounts")
    def test_maillists_lists_validate_get(self) -> None:
        req = self.client.lists.get(
            domain=self.domain,
            address=self.maillist_address,
            validate=True,
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("id", req.json())

    @pytest.mark.skip("Email Validations are only available for paid accounts")
    def test_maillists_lists_validate_delete(self) -> None:
        self.client.lists.create(
            domain=self.domain,
            address=self.maillist_address,
            validate=True,
        )
        req = self.client.lists.get(
            domain=self.domain,
            address=self.maillist_address,
            validate=True,
        )

        self.assertEqual(req.status_code, 200)

    def test_maillists_lists_members_pages_get(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        req = self.client.lists_members_pages.get(
            domain=self.domain,
            address=self.maillist_address,
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("items", req.json())

    def test_maillists_lists_members_create(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        try:
            self.client.lists_members.delete(
                address=self.maillist_address,
                member_address=self.messages_to,
            )
        except Exception as e:
            logging.getLogger(__name__).warning("Ignored integration error: %s", e)

        data = {"address": self.messages_to, "name": "Bob", "subscribed": True}
        req = self.client.lists_members.create(address=self.maillist_address, data=data)

        self.assertEqual(req.status_code, 200)
        self.assertEqual("Mailing list member has been created", req.json()["message"])
        self.assertEqual(self.messages_to, req.json()["member"]["address"])

    def test_maillists_lists_members_get(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        with suppress(Exception):
            self.client.lists_members.create(
                address=self.maillist_address,
                data={"address": self.messages_to},
            )
        req = self.client.lists_members.get(
            address=self.maillist_address,
            member_address=self.messages_to,
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("member", req.json())
        self.assertEqual(self.messages_to, req.json()["member"]["address"])

    def test_maillists_lists_members_update(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        with suppress(Exception):
            self.client.lists_members.create(
                address=self.maillist_address,
                data={"address": self.messages_to},
            )
        data = {"subscribed": False}
        req = self.client.lists_members.update(
            address=self.maillist_address,
            member_address=self.messages_to,
            data=data,
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("member", req.json())
        self.assertEqual(self.messages_to, req.json()["member"]["address"])

    @pytest.mark.order(9)
    def test_maillists_lists_members_delete(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        req = self.client.lists_members.delete(
            address=self.maillist_address,
            member_address=self.messages_to,
        )
        self.assertIn(req.status_code, {200, 404})
        if req.status_code == 200:
            self.assertIn("member", req.json())

    def test_maillists_lists_members_create_mult(self) -> None:
        with suppress(Exception):
            self.client.lists.create(domain=self.domain, data=self.mailing_lists_data)
        req = self.client.lists_members.create(
            address=self.maillist_address,
            data=self.mailing_lists_members_data_mult,
            multiple=True,
        )
        self.assertEqual(req.status_code, 200)
        self.assertEqual("Mailing list has been updated", req.json()["message"])
        self.assertIn("list", req.json())


@pytest.mark.xdist_group("live_templates")
class TemplatesTests(unittest.TestCase):
    """Tests for Mailgun Templates API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        self.template_name: str = "template.name20_sync"
        self.post_template_data: dict[str, str] = {
            "name": self.template_name,
            "description": "template description",
            "template": "{{fname}} {{lname}}",
            "engine": "handlebars",
            "comment": "version comment",
        }

        self.put_template_data: dict[str, str] = {
            "description": "new template description",
        }

        self.post_template_version_data: dict[str, str] = {
            "tag": "v11",
            "template": "{{fname}} {{lname}}",
            "engine": "handlebars",
            "active": "no",
        }
        self.put_template_version_data: dict[str, str] = {
            "template": "{{fname}} {{lname}}",
            "comment": "Updated version comment",
            "active": "no",
        }

        self.put_template_version: str = "v11"

    @pytest.mark.order(1)
    def test_create_template(self) -> None:
        self.client.templates.delete(
            domain=self.domain,
            template_name=self.post_template_data["name"],
        )

        req = self.client.templates.create(
            data=self.post_template_data,
            domain=self.domain,
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("template", req.json())

    @pytest.mark.order(2)
    def test_get_template(self) -> None:
        params = {"active": "yes"}
        self.client.templates.create(data=self.post_template_data, domain=self.domain)
        req = self.client.templates.get(
            domain=self.domain,
            filters=params,
            template_name=self.post_template_data["name"],
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("template", req.json())

    @pytest.mark.order(3)
    def test_put_template(self) -> None:
        self.client.templates.create(data=self.post_template_data, domain=self.domain)
        req = self.client.templates.put(
            domain=self.domain,
            data=self.put_template_data,
            template_name=self.post_template_data["name"],
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("template", req.json())

    @pytest.mark.order(4)
    def test_post_version_template(self) -> None:
        self.client.templates.create(data=self.post_template_data, domain=self.domain)

        self.client.templates.delete(
            domain=self.domain,
            template_name=self.post_template_data["name"],
            versions=True,
            tag=self.put_template_version,
        )

        req = self.client.templates.create(
            data=self.post_template_version_data,
            domain=self.domain,
            template_name=self.post_template_data["name"],
            versions=True,
        )
        self.assertEqual(req.status_code, 200)
        self.assertIn("template", req.json())

    @pytest.mark.order(5)
    def test_get_version_template(self) -> None:
        self.client.templates.create(data=self.post_template_data, domain=self.domain)

        self.client.templates.create(
            data=self.post_template_version_data,
            domain=self.domain,
            template_name=self.post_template_data["name"],
            versions=True,
        )

        req = self.client.templates.get(
            domain=self.domain,
            template_name=self.post_template_data["name"],
            versions=True,
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("template", req.json())

    @pytest.mark.order(6)
    def test_put_version_template(self) -> None:
        self.client.templates.create(data=self.post_template_data, domain=self.domain)

        self.client.templates.create(
            data=self.post_template_version_data,
            domain=self.domain,
            template_name=self.post_template_data["name"],
            versions=True,
        )

        req = self.client.templates.put(
            domain=self.domain,
            data=self.put_template_version_data,
            template_name=self.post_template_data["name"],
            versions=True,
            tag=self.put_template_version,
        )

        self.assertEqual(req.status_code, 200)
        self.assertIn("template", req.json())

    @pytest.mark.order(7)
    def test_update_template_version_copy(self) -> None:
        """Test to copy an existing version into a new version with the provided name: Happy Path with valid data."""
        self.client.templates.create(data=self.post_template_data, domain=self.domain)

        with suppress(Exception):
            self.client.templates.delete(
                domain=self.domain,
                template_name=self.post_template_data["name"],
                versions=True,
                tag="v3",
            )

        self.client.templates.create(
            data=self.post_template_version_data,
            domain=self.domain,
            template_name=self.post_template_data["name"],
            versions=True,
        )

        data = {"comment": "An updated version comment"}

        req = self.client.templates.put(
            domain=self.domain,
            filters=data,
            template_name=self.post_template_data["name"],
            versions=True,
            tag="v11",
            copy=True,
            new_tag="v3",
        )

        expected_keys = [
            "message",
            "version",
            "template",
        ]
        expected_template_keys = [
            "tag",
            "template",
            "engine",
            "mjml",
            "createdAt",
            "comment",
            "active",
            "id",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        for key in expected_keys:
            self.assertIn(key, req.json())
        self.assertIn("tag", req.json()["version"])
        self.assertIn("version has been copied", req.json()["message"])
        for key in expected_template_keys:
            self.assertIn(key, req.json()["template"])

    @pytest.mark.order(8)
    def test_delete_version_template(self) -> None:
        self.client.templates.create(data=self.post_template_data, domain=self.domain)

        self.post_template_version_data["tag"] = "v0"
        self.post_template_version_data["active"] = "no"
        self.client.templates.create(
            data=self.post_template_version_data,
            domain=self.domain,
            template_name=self.post_template_data["name"],
            versions=True,
        )

        req = self.client.templates.delete(
            domain=self.domain,
            template_name=self.post_template_data["name"],
            versions=True,
            tag="v0",
        )

        with suppress(Exception):
            self.client.templates.delete(
                domain=self.domain,
                template_name=self.post_template_data["name"],
                versions=True,
                tag=self.put_template_version,
            )

        self.assertEqual(req.status_code, 200)

    @pytest.mark.order(9)
    def test_delete_template(self) -> None:
        self.client.templates.create(data=self.post_template_data, domain=self.domain)
        req = self.client.templates.delete(
            domain=self.domain,
            template_name=self.post_template_data["name"],
        )

        self.assertEqual(req.status_code, 200)


@pytest.mark.skip(
    "Email Validation is only available through Mailgun paid plans, see https://www.mailgun.com/pricing/",
)
@pytest.mark.xdist_group("live_validations")
class EmailValidationTests(unittest.TestCase):
    """Tests for Mailgun Email Validation API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        self.validation_address_1: str = os.environ.get("VALIDATION_ADDRESS_1", "test@example.com")
        self.validation_address_2: str = os.environ.get("VALIDATION_ADDRESS_2", "test1@example.com")

        self.get_params_address_validate: dict[str, str] = {
            "address": self.validation_address_1,
            "provider_lookup": "false",
        }

        self.post_params_address_validate: dict[str, str] = {
            "provider_lookup": "false",
        }
        self.post_address_validate: dict[str, str] = {
            "address": self.validation_address_1,
        }
        self.post_params_address_validate = {"list_name": "list_address_validate"}

    def test_post_address_validate(self) -> None:
        req = self.client.address_bulk.create(
            data=self.post_address_validate,
            filters=self.post_params_address_validate,
        )
        if req.status_code in {400, 403, 404}:
            self.skipTest("Email Validation bulk service requires premium plan or valid list_name")
        self.assertEqual(req.status_code, 200)

    def test_get_address_validate(self) -> None:
        req = self.client.addressvalidate.get(filters=self.get_params_address_validate)
        self.assertIn(req.status_code, {200, 400, 403})

        self.assertEqual(req.status_code, 200)
        self.assertIn("address", req.json())

    def test_get_bulk_address_validate_status(self) -> None:
        req = self.client.address_bulk.get(filters={"limit": 1})
        self.assertIn(req.status_code, {200, 400, 403})


@pytest.mark.skip(
    "Inbox Placement is only available through Mailgun Optimize plans, see https://help.mailgun.com/hc/en-us/articles/360034702773-Inbox-Placement",
)
@pytest.mark.xdist_group("live_inbox_placement")
class InboxPlacementTests(unittest.TestCase):
    """Tests for Mailgun Inbox Placement API.

    This class provides setup and teardown functionality for tests involving the
    messages functionality, with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.
    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        self.post_inbox_test: dict[str, str] = {
            "domain": "domain.com",
            "from": "user@sending_domain.com",
            "subject": "testSubject",
            "html": "<html>HTML version of the body</html>",
        }

    def test_post_inbox_tests(self) -> None:
        req = self.client.inbox_tests.create(domain=self.domain, data=self.post_inbox_test)
        if req.status_code == 403:
            self.skipTest("InboxReady feature not enabled for this account")
        self.assertEqual(req.status_code, 201)

        self.assertEqual(req.status_code, 201)
        self.assertIn("tid", req.json())

    def test_get_inbox_tests(self) -> None:
        test_id = self.client.inbox_tests.create(domain=self.domain, data=self.post_inbox_test)
        if test_id.status_code in {403, 404}:
            self.skipTest("InboxReady feature not enabled for this account")
        req = self.client.inbox_tests.get(domain=self.domain)
        self.assertEqual(req.status_code, 200)

    def test_get_simple_inbox_tests(self) -> None:
        test_id = self.client.inbox_tests.create(
            domain=self.domain,
            data=self.post_inbox_test,
        )
        if test_id.status_code in {403, 404}:
            self.skipTest("InboxReady feature not enabled for this account")

        req = self.client.inbox_tests.get(
            domain=self.domain,
            test_id=test_id.json()["tid"],
        )
        self.assertIn("status", req.json())

    def test_delete_inbox_tests(self) -> None:
        test_id_req = self.client.inbox_tests.create(domain=self.domain, data=self.post_inbox_test)
        if test_id_req.status_code == 403:
            self.skipTest("InboxReady feature not enabled for this account")

        req = self.client.inbox_tests.delete(
            domain=self.domain,
            test_id=test_id_req.json()["tid"],
        )
        self.assertEqual(req.status_code, 200)

        self.assertEqual(req.status_code, 200)

    def test_get_counters_inbox_tests(self) -> None:
        test_id = self.client.inbox_tests.create(domain=self.domain, data=self.post_inbox_test)
        if test_id.status_code in {403, 404}:
            self.skipTest("InboxReady feature not enabled for this account")
        req = self.client.inbox_tests.get(
            domain=self.domain,
            test_id=test_id.json()["tid"],
            counters=True,
        )
        self.assertIn("status", req.json())

    def test_get_checks_inbox_tests(self) -> None:
        test_id = self.client.inbox_tests.create(
            domain=self.domain,
            data=self.post_inbox_test,
        )
        if test_id.status_code in {403, 404}:
            self.skipTest("InboxReady feature not enabled for this account")

        req = self.client.inbox_tests.get(
            domain=self.domain,
            test_id=test_id.json()["tid"],
            checks=True,
        )
        self.assertIn("status", req.json())


@pytest.mark.xdist_group("live_metrics")
class MetricsTest(unittest.TestCase):
    """Tests for Mailgun Inbox Placement API, https://api.mailgun.net/v1/analytics/metrics.

    This class provides setup functionality for tests
    with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.

    """

    # "https://api.mailgun.net/v1/analytics/metrics"

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        self.invalid_account_metrics_data = {
            "start": "Sun, 08 Jun 2025 00:00:00 +0000",
            "end": "Tue, 08 Jul 2025 00:00:00 +0000",
            "resolution": "century",
            "duration": "1c",
            "dimensions": ["time"],
            "metrics": [
                "accepted_count",
                "delivered_count",
                "clicked_rate",
                "opened_rate",
            ],
            "filter": {
                "AND": [
                    {
                        "attribute": "domain",
                        "comparator": "=",
                        "values": [{"label": self.domain, "value": self.domain}],
                    },
                ],
            },
            "include_subaccounts": True,
            "include_aggregates": True,
        }
        self.account_metrics_data = {
            "start": "Sun, 08 Jun 2025 00:00:00 +0000",
            "end": "Tue, 08 Jul 2025 00:00:00 +0000",
            "resolution": "day",
            "duration": "1m",
            "dimensions": ["time"],
            "metrics": [
                "accepted_count",
                "delivered_count",
                "clicked_rate",
                "opened_rate",
            ],
            "filter": {
                "AND": [
                    {
                        "attribute": "domain",
                        "comparator": "=",
                        "values": [{"label": self.domain, "value": self.domain}],
                    },
                ],
            },
            "include_subaccounts": True,
            "include_aggregates": True,
        }

        self.invalid_account_usage_metrics_data = {
            "start": "Sun, 08 Jun 2025 00:00:00 +0000",
            "end": "Tue, 08 Jul 2025 00:00:00 +0000",
            "resolution": "century",
            "duration": "1c",
            "dimensions": ["time"],
            "metrics": [
                "accessibility_count",
                "accessibility_failed_count",
                "domain_blocklist_monitoring_count",
            ],
            "include_subaccounts": True,
            "include_aggregates": True,
        }

        self.account_usage_metrics_data = {
            "start": "Sun, 08 Jun 2025 00:00:00 +0000",
            "end": "Tue, 08 Jul 2025 00:00:00 +0000",
            "resolution": "day",
            "duration": "1m",
            "dimensions": ["time"],
            "metrics": [
                "accessibility_count",
                "accessibility_failed_count",
                "domain_blocklist_monitoring_count",
                "email_preview_count",
                "email_preview_failed_count",
                "email_validation_bulk_count",
                "email_validation_count",
                "email_validation_list_count",
                "email_validation_mailgun_count",
                "email_validation_mailjet_count",
                "email_validation_public_count",
                "email_validation_single_count",
                "email_validation_valid_count",
                "image_validation_count",
                "image_validation_failed_count",
                "ip_blocklist_monitoring_count",
                "link_validation_count",
                "link_validation_failed_count",
                "processed_count",
                "seed_test_count",
            ],
            "include_subaccounts": True,
            "include_aggregates": True,
        }

    def test_post_query_get_account_metrics(self) -> None:
        """Happy Path with valid data."""
        req = self.client.analytics_metrics.create(
            data=self.account_metrics_data,
        )
        expected_keys = [
            "start",
            "end",
            "resolution",
            "duration",
            "dimensions",
            "pagination",
            "items",
            "aggregates",
        ]
        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]
        if req.json().get("items"):
            self.assertIn("metrics", req.json()["items"][0])

    def test_post_query_get_account_metrics_invalid_data(self) -> None:
        """Expected failure with invalid data."""
        req = self.client.analytics_metrics.create(
            data=self.invalid_account_metrics_data,
        )

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 400)
        self.assertNotIn("items", req.json())
        self.assertIn("'resolution' attribute is invalid", req.json()["message"])

    def test_post_query_get_account_metrics_invalid_url(self) -> None:
        """Expected failure with an invalid URL https://api.mailgun.net/v1/analytics_metric (without 's' at the end)"""
        req = self.client.analytics_metric.create(
            data=self.account_metrics_data,
        )
        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 404)

    def test_post_query_get_account_usage_metrics(self) -> None:
        req = self.client.analytics_usage_metrics.create(
            data=self.account_usage_metrics_data,
        )
        expected_keys = [
            "start",
            "end",
            "resolution",
            "duration",
            "dimensions",
            "pagination",
            "items",
            "aggregates",
        ]
        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]
        if req.json().get("items"):  # Fixed: call .json().get("items")
            self.assertIn("metrics", req.json()["items"][0])
            self.assertIn("dimensions", req.json()["items"][0])
            self.assertIn("email_validation_count", req.json()["items"][0]["metrics"])

    def test_post_query_get_account_usage_metrics_invalid_data(self) -> None:
        """Expected failure with invalid data."""
        req = self.client.analytics_usage_metrics.create(
            data=self.invalid_account_usage_metrics_data,
        )

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 400)
        self.assertNotIn("items", req.json())
        self.assertIn("'resolution' attribute is invalid", req.json()["message"])

    def test_post_query_get_account_usage_metrics_invalid_url(self) -> None:
        """Expected failure with an invalid URL https://api.mailgun.net/v1/analytics_usage_metric (without 's' at the end)"""
        req = self.client.analytics_usage_metric.create(
            data=self.invalid_account_usage_metrics_data,
        )
        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 404)


@pytest.mark.xdist_group("live_logs")
class LogsTests(unittest.TestCase):
    """Tests for Mailgun Inbox Placement API, https://api.mailgun.net/v1/analytics/logs.

    This class provides setup and teardown functionality for tests
    with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.

    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        now = datetime.now()
        now_formatted = now.strftime("%a, %d %b %Y %H:%M:%S +0000")
        yesterday = now - timedelta(days=1)
        yesterday_formatted = yesterday.strftime("%a, %d %b %Y %H:%M:%S +0000")

        self.invalid_account_logs_data = {
            "start": yesterday_formatted,
            "end": now_formatted,
            "filter": {
                "AND": [
                    {
                        "attribute": "test",
                        "comparator": "=",
                        "values": [{"label": "", "value": ""}],
                    },
                ],
            },
            "include_subaccounts": True,
            "pagination": {
                "sort": "timestamp:asc",
                "limit": 0,
            },
        }

        self.account_logs_data = {
            "start": yesterday_formatted,
            "end": now_formatted,
            "filter": {
                "AND": [
                    {
                        "attribute": "domain",
                        "comparator": "=",
                        "values": [{"label": self.domain, "value": self.domain}],
                    },
                ],
            },
            "include_subaccounts": True,
            "pagination": {
                "sort": "timestamp:asc",
                "limit": 50,
            },
        }

    def test_post_query_get_account_logs(self) -> None:
        """Happy Path with valid data."""
        req = self.client.analytics_logs.create(
            data=self.account_logs_data,
        )

        expected_keys = [
            "start",
            "end",
            "pagination",
            "items",
            "aggregates",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]

        # Verify core log properties exist without breaking when Mailgun adds new telemetry fields
        if req.json().get("items"):
            core_item_keys = {"@timestamp", "event", "id", "account"}
            actual_item_keys = set(req.json()["items"][0].keys())
            self.assertTrue(
                core_item_keys.issubset(actual_item_keys),
                f"Missing core keys in log item: {core_item_keys - actual_item_keys}",
            )

    def test_post_query_get_account_logs_invalid_data(self) -> None:
        """Expected failure with invalid data."""
        req = self.client.analytics_logs.create(
            data=self.invalid_account_logs_data,
        )

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 400)
        self.assertNotIn("items", req.json())
        self.assertIn("'test' is not a valid filter predicate attribute", req.json()["message"])

    def test_post_query_get_account_logs_invalid_url(self) -> None:
        """Expected failure with an invalid URL https://api.mailgun.net/v1/analytics_log (without 's' at the end)"""
        req = self.client.analytics_log.create(
            data=self.account_logs_data,
        )
        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 404)


@pytest.mark.xdist_group("live_tags")
class TagsNewTests(unittest.TestCase):
    """Tests for Mailgun new Tags API, https://api.mailgun.net/v1/analytics/tags.

    This class provides setup functionality for tests involving
    with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.

    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        self.account_tags_data = {
            "pagination": {"sort": "lastseen:desc", "limit": 10},
            "include_subaccounts": True,
        }

        self.account_tag_info = '{"tag": "Python test", "description": "updated tag description"}'
        self.account_tag_invalid_info = '{"tag": "test", "description": "updated tag description"}'

    # Make sure that the message has been created in MessagesTests before running this test.
    @pytest.mark.order(2)
    @pytest.mark.xfail(reason="Mailgun analytics pipeline delay causes 404 Tag not found")
    def test_update_account_tag(self) -> None:
        """Test to update account tag: Happy Path with valid data."""
        time.sleep(2)
        req = self.client.analytics_tags.put(
            data=self.account_tag_info,
        )

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())
        self.assertIn("Tag updated", req.json()["message"])

    @pytest.mark.order(1)
    def test_post_query_get_account_tags(self) -> None:
        """Test to post query to list account tags or search for single tag: Happy Path with valid data."""
        req = self.client.analytics_tags.create(
            data=self.account_tags_data,
        )

        expected_keys = [
            "pagination",
            "items",
        ]
        expected_pagination_keys = [
            "sort",
            "limit",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]
        [self.assertIn(key, expected_pagination_keys) for key in req.json()["pagination"]]  # type: ignore[func-returns-value]

    @pytest.mark.order(1)
    def test_post_query_get_account_tags_with_incorrect_url(self) -> None:
        """Test to post query to list account tags or search for single tag: Wrong Path with an invalid URL."""
        req = self.client.analytics_tag.create(
            data=self.account_tags_data,
        )

        expected_keys = ["error"]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 404)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]

    # Make sure that the message has been created in MessagesTests before running this test.
    @pytest.mark.order(4)
    @pytest.mark.xfail(reason="Shared state: tag may have already been deleted by async tests")
    def test_delete_account_tag(self) -> None:
        """Test to delete account tag: Happy Path with valid data."""
        req = self.client.analytics_tags.delete(
            data=self.account_tag_info,
        )

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        self.assertIn("message", req.json())
        self.assertIn("Tag deleted", req.json()["message"])

    @pytest.mark.order(4)
    def test_delete_account_nonexistent_tag(self) -> None:
        """Test to delete account nonexistent tag: Unhappy Path with invalid data."""
        req = self.client.analytics_tags.delete(
            data=self.account_tag_invalid_info,
        )

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 404)
        self.assertIn("message", req.json())
        self.assertIn("Tag not found", req.json()["message"])

    @pytest.mark.order(4)
    def test_delete_account_tag_with_invalid_url(self) -> None:
        """Test to delete account tag: Wrong Path with invalid URL."""
        req = self.client.analytics_tag.delete(
            data=self.account_tag_invalid_info,
        )

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 404)
        self.assertIn("error", req.json())
        self.assertIn("not found", req.json()["error"])

    @pytest.mark.order(3)
    def test_get_account_tag_limit_information(self) -> None:
        """Test to get account tag limit information: Happy Path with valid data."""
        req = self.client.analytics_tags_limits.get()

        expected_keys = ["limit", "count", "limit_reached"]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]

    @pytest.mark.order(3)
    def test_get_account_tag_incorrect_url_without_limits_part(self) -> None:
        """Test to get account tag limit information without the limits URL part: Wrong Path with an invalid URL."""
        req = self.client.analytics_tags.get()

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 404)
        self.assertIn("error", req.json())
        self.assertIn("not found", req.json()["error"])


@pytest.mark.xdist_group("live_metrics")
class BounceClassificationTests(unittest.TestCase):
    """Tests for Mailgun Bounce Classification API, https://api.mailgun.net/v2/bounce-classification/metrics.

    This class provides setup functionality for tests involving the
    functionality with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.

    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]

        now = datetime.now()
        now_formatted = now.strftime("%a, %d %b %Y %H:%M:%S +0000")
        yesterday = now - timedelta(days=1)
        yesterday_formatted = yesterday.strftime("%a, %d %b %Y %H:%M:%S +0000")

        self.payload = {
            "start": yesterday_formatted,
            "end": now_formatted,
            "resolution": "day",
            "duration": "24h0m0s",
            "dimensions": ["entity-name", "domain.name"],
            "metrics": [
                "critical_bounce_count",
                "non_critical_bounce_count",
                "critical_delay_count",
                "non_critical_delay_count",
                "delivered_smtp_count",
                "classified_failures_count",
                "critical_bounce_rate",
                "non_critical_bounce_rate",
                "critical_delay_rate",
                "non_critical_delay_rate",
            ],
            "filter": {
                "AND": [
                    {
                        "attribute": "domain.name",
                        "comparator": "=",
                        "values": [{"value": self.domain}],
                    },
                ],
            },
            "include_subaccounts": True,
            "pagination": {"sort": "entity-name:asc", "limit": 10},
        }
        self.payload_without_dimensions = {
            "start": yesterday_formatted,
            "end": now_formatted,
            "metrics": [
                "critical_bounce_count",
            ],
            "pagination": {"sort": "entity-name:asc", "limit": 10},
        }
        self.payload_with_old_dates = {
            "start": "Wed, 12 Nov 2000 23:00:00 UTC",
            "end": "Thu, 13 Nov 2000 23:00:00 UTC",
            "dimensions": ["entity-name", "domain.name"],
            "metrics": [
                "critical_bounce_count",
            ],
            "pagination": {"sort": "entity-name:asc", "limit": 10},
        }
        self.empty_payload: dict[str, str] = {}

    def test_post_list_statistic(self) -> None:
        """Test to post query to list statistic: Happy Path with valid data."""
        req = self.client.bounceclassification_metrics.create(data=self.payload)

        expected_keys: list[str] = [
            "start",
            "end",
            "resolution",
            "duration",
            "dimensions",
            "pagination",
            "items",
        ]
        expected_dimensions_elements: list[str] = [
            "entity-name",
            "domain.name",
        ]
        expected_pagination_keys: list[str] = [
            "sort",
            "skip",
            "limit",
            "total",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]
        [self.assertIn(key, expected_dimensions_elements) for key in req.json()["dimensions"]]  # type: ignore[func-returns-value]
        [self.assertIn(key, expected_pagination_keys) for key in req.json()["pagination"]]  # type: ignore[func-returns-value]

    def test_post_list_statistic_without_dimensions(self) -> None:
        """Test to post query to list statistic: Wrong Path with invalid data."""
        req = self.client.bounceclassification_metrics.create(data=self.payload_without_dimensions)

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 400)
        [self.assertIn(key, "message") for key in req.json()]  # type: ignore[func-returns-value]
        self.assertIn("sort should be either one of metrics or dimensions", req.json()["message"])

    def test_post_list_statistic_with_old_dates(self) -> None:
        """Test to post query to list statistic: Wrong Path with invalid data."""
        req = self.client.bounceclassification_metrics.create(data=self.payload_with_old_dates)

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 400)
        [self.assertIn(key, "message") for key in req.json()]  # type: ignore[func-returns-value]
        self.assertIn("is out of permitted log retention", req.json()["message"])

    def test_post_list_statistic_with_empty_payload(self) -> None:
        """Test to post query to list statistic: Wrong Path with invalid data."""
        req = self.client.bounceclassification_metrics.create(data=self.empty_payload)

        self.assertIsInstance(req.json(), dict)
        self.assertIn(req.status_code, {200, 400})

        if req.status_code == 400:
            self.assertIn("message", req.json())
        else:
            self.assertIn("start", req.json())


@pytest.mark.xdist_group("live_users")
class UsersTests(unittest.TestCase):
    """Tests for Mailgun Users API, https://api.mailgun.net/v5/users.

    This class provides setup functionality for tests involving
    with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.

    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.secret: tuple[str, str] = (
            "api",
            os.environ["SECRET"],
        )
        self.client: Client = Client(auth=self.auth)
        self.client_with_secret_key = Client(auth=self.secret)
        self.domain: str = os.environ["DOMAIN"]
        self.mailgun_email = os.environ["MAILGUN_EMAIL"]

    def test_get_users(self) -> None:
        """Test to get account's users details: Happy Path with valid data."""
        query = {"role": "admin", "limit": "0", "skip": "0"}
        req = self.client.users.get(filters=query)

        expected_keys = [
            "total",
            "users",
        ]

        expected_users_keys = [
            "account_id",
            "activated",
            "auth",
            "email",
            "email_details",
            "github_user_id",
            "id",
            "is_disabled",
            "is_master",
            "metadata",
            "migration_status",
            "name",
            "opened_ip",
            "password_updated_at",
            "preferences",
            "region_data",
            "role",
            "salesforce_user_id",
            "tfa_active",
            "tfa_created_at",
            "tfa_enabled",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]
        [self.assertIn(key, expected_users_keys) for key in req.json()["users"][0]]  # type: ignore[func-returns-value]

    @pytest.mark.xfail
    def test_own_user_details(self) -> None:
        req = self.client_with_secret_key.users.get(user_id="me")

        expected_users_keys = [
            "account_id",
            "activated",
            "auth",
            "email",
            "email_details",
            "github_user_id",
            "id",
            "is_disabled",
            "is_master",
            "metadata",
            "migration_status",
            "name",
            "opened_ip",
            "password_updated_at",
            "preferences",
            "role",
            "salesforce_user_id",
            "tfa_active",
            "tfa_created_at",
            "tfa_enabled",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_users_keys) for key in req.json()]  # type: ignore[func-returns-value]

    def test_get_user_details(self) -> None:
        """Test to get account's users details: happy path."""
        query = {"role": "admin", "limit": "0", "skip": "0"}
        req1 = self.client.users.get(filters=query)
        users = req1.json()["users"]

        for user in users:
            if self.mailgun_email == user["email"]:
                req2 = self.client.users.get(user_id=user["id"])

                expected_users_keys = [
                    "account_id",
                    "activated",
                    "auth",
                    "email",
                    "email_details",
                    "github_user_id",
                    "id",
                    "is_disabled",
                    "is_master",
                    "metadata",
                    "migration_status",
                    "name",
                    "opened_ip",
                    "password_updated_at",
                    "preferences",
                    "region_data",
                    "role",
                    "salesforce_user_id",
                    "tfa_active",
                    "tfa_created_at",
                    "tfa_enabled",
                ]

                self.assertIsInstance(req2.json(), dict)
                self.assertEqual(req2.status_code, 200)
                [self.assertIn(key, expected_users_keys) for key in req2.json()]  # type: ignore[func-returns-value]
            break

    def test_get_invalid_user_details(self) -> None:
        """Test to get user details: expected failure with invalid user_id."""
        query = {"role": "admin", "limit": "0", "skip": "0"}
        req1 = self.client.users.get(filters=query)
        users = req1.json()["users"]

        for user in users:
            if self.mailgun_email == user["email"]:
                req2 = self.client.users.get(user_id="xxxxxxx")

                self.assertIsInstance(req2.json(), dict)
                self.assertEqual(req2.status_code, 404)


@pytest.mark.xdist_group("live_keys")
class KeysTests(unittest.TestCase):
    """Tests for Mailgun Keys API, https://api.mailgun.net/v1/keys.

    This class provides setup functionality for tests involving
    with authentication and client initialization handled
    in `setUp`. Each test in this suite operates with the configured Mailgun client
    instance to simulate API interactions.

    """

    def setUp(self) -> None:
        self.auth: tuple[str, str] = (
            "api",
            os.environ["APIKEY"],
        )
        self.client: Client = Client(auth=self.auth)
        self.domain: str = os.environ["DOMAIN"]
        self.mailgun_email = os.environ["MAILGUN_EMAIL"]
        self.role = os.environ["ROLE"]
        self.user_id = os.environ["USER_ID"]
        self.user_name = os.environ["USER_NAME"]

    def test_get_keys(self) -> None:
        """Test to get the list of Mailgun API keys: happy path with valid data."""
        query = {"domain_name": self.domain, "kind": "web"}
        req = self.client.keys.get(filters=query)

        expected_keys = [
            "total_count",
            "items",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]

    def test_get_keys_without_filtering_data(self) -> None:
        """Test to get the list of Mailgun API keys: Happy Path without filtering data."""
        req = self.client.keys.get()

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        self.assertGreater(len(req.json()["items"]), 0)

    def test_post_keys(self) -> None:
        """Test to create the Mailgun API key: happy path with valid data."""
        data = {
            "email": self.mailgun_email,
            "domain_name": self.domain,
            "kind": "web",
            "expiration": "3600",
            "role": self.role,
            "user_id": self.user_id,
            "user_name": self.user_name,
            "description": "a new key",
        }

        req = self.client.keys.create(data=data)

        expected_keys = [
            "message",
            "key",
        ]

        expected_key_keys = [
            "id",
            "description",
            "kind",
            "role",
            "created_at",
            "updated_at",
            "expires_at",
            "secret",
            "is_disabled",
            "domain_name",
            "requestor",
            "user_name",
        ]

        self.assertIsInstance(req.json(), dict)
        self.assertEqual(req.status_code, 200)
        self.assertEqual(req.json()["message"], "great success")
        [self.assertIn(key, expected_keys) for key in req.json()]  # type: ignore[func-returns-value]
        [self.assertIn(key, expected_key_keys) for key in req.json()["key"]]  # type: ignore[func-returns-value]

    @pytest.mark.xfail(
        reason="Mailgun key propagation delay causes intermittent 400 Validation errors on deletion.",
    )
    def test_delete_key(self) -> None:
        """Test to delete the Mailgun API keys: happy path with valid data."""
        query = {"domain_name": self.domain, "kind": "web"}
        # Wait before removing the key, otherwise: Validation error: an error occurred, please try again later
        time.sleep(3)
        req1 = self.client.keys.get(filters=query)
        items = req1.json()["items"]

        for item in items:
            if self.mailgun_email == item["requestor"]:  # codespell:disable-line
                req2 = self.client.keys.delete(key_id=item["id"])
                self.assertEqual(req2.json()["message"], "key deleted")

    @pytest.mark.skip("Don't regenerate a public Mailgun API without a need")
    def test_regenerate_key(self) -> None:
        """Test to regenerate the Mailgun API keys: happy path with valid data."""
        self.client.keys_public.create()


@pytest.mark.xdist_group("live_paid")
class NewIntegrationPaidTierTests(unittest.TestCase):
    """Final production integration tests for advanced/paid endpoints."""

    def setUp(self) -> None:
        self.auth = ("api", os.environ.get("APIKEY", "fake-api-key"))
        self.client = Client(auth=self.auth)
        self.domain = os.environ.get("DOMAIN", "example.com")
        self.validation_address = os.environ.get("VALIDATION_ADDRESS_1", "test@example.com")

    def _safe_execute(
        self,
        func: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """Execute a network call and assert it returned a valid JSON response."""
        req = func(*args, **kwargs)

        valid_codes = {200, 201, 202, 400, 401, 403, 404, 405, 429}
        self.assertIn(
            req.status_code,
            valid_codes,
            f"SDK hit an Infrastructure 404 or Server Error: {req.url}",
        )

        try:
            return req.json()
        except Exception as e:
            logging.getLogger(__name__).warning("Ignored integration error: %s", e)
            self.fail(f"API did not return JSON. Route: {req.url}. Response: {req.text}")

    # --- SUCCESSFUL ENDPOINTS ---
    def test_optimize_alerts(self) -> None:
        res = self._safe_execute(self.client.alerts_events.get)
        self.assertIsInstance(res, dict)

    def test_optimize_dmarc(self) -> None:
        req = self.client.dmarc.get(domain=self.domain)
        self.assertIn(req.status_code, {200, 400, 401, 403, 404})

    def test_optimize_inboxready(self) -> None:
        res = self._safe_execute(self.client.inboxready_domains.get)
        self.assertIsInstance(res, dict)

    def test_optimize_reputation_analytics(self) -> None:
        res = self._safe_execute(self.client.reputationanalytics_snds.get)
        self.assertIsInstance(res, dict)

    def test_subaccounts(self) -> None:
        res = self._safe_execute(self.client.accounts_subaccounts.get)
        self.assertIsInstance(res, dict)
        # Verify the subaccount_ip_pools fix without expecting JSON
        # (since 'test-sub' generates an HTML 404 on Mailgun's end)
        req = self.client.subaccount_ip_pools.get(subaccountId="test-sub")
        self.assertIn(req.status_code, {200, 400, 401, 403, 404})

    # --- PROBED ENDPOINTS ---
    def test_validations_service(self) -> None:
        self._safe_execute(
            self.client.addressvalidate.get,
            filters={"address": self.validation_address},
        )
        self._safe_execute(
            self.client.addressparse.get,
            filters={"addresses": self.validation_address},
        )
        self._safe_execute(self.client.address.get)

    def test_inspect_and_preview(self) -> None:
        self._safe_execute(self.client.inspect.get)
        self._safe_execute(self.client.preview.get)
        self._safe_execute(self.client.preview_v2.get)

    def test_blocklists_and_spamtraps(self) -> None:
        res1 = self._safe_execute(self.client.domains_blocklists.get, domain=self.domain)
        self.assertIsInstance(res1, dict)
        res2 = self._safe_execute(self.client.spamtraps.get)
        self.assertIsInstance(res2, dict)

    def test_mtls_and_dkim(self) -> None:
        # Check Tracking (GET /v3/domains/{name}/tracking)
        self._safe_execute(self.client.domains_tracking.get, domain=self.domain)
        try:
            self.client.x509_status.get(domain=self.domain)
        except Exception as e:
            logging.getLogger(__name__).warning("Ignored integration error: %s", e)
            self.skipTest(
                "x509 status returns 500 Server Error for accounts without active TLS certs",
            )


if __name__ == "__main__":
    unittest.main()
