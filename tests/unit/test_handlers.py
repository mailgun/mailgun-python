from urllib.parse import urlparse

import pytest

from mailgun.handlers.bounce_classification_handler import handle_bounce_classification
from mailgun.handlers.default_handler import handle_default
from mailgun.handlers.domains_handler import (
    handle_dkimkeys,
    handle_domainlist,
    handle_domains,
    handle_mailboxes_credentials,
    handle_sending_queues,
    handle_webhooks,
)
from mailgun.handlers.email_validation_handler import handle_address_validate
from mailgun.handlers.error_handler import ApiError
from mailgun.handlers.inbox_placement_handler import handle_inbox
from mailgun.handlers.ip_pools_handler import handle_ippools
from mailgun.handlers.ips_handler import handle_ips
from mailgun.handlers.keys_handler import handle_keys
from mailgun.handlers.mailinglists_handler import handle_lists
from mailgun.handlers.messages_handler import handle_resend_message
from mailgun.handlers.metrics_handler import handle_metrics
from mailgun.handlers.routes_handler import handle_routes
from mailgun.handlers.suppressions_handler import (
    handle_bounces,
    handle_complaints,
    handle_unsubscribes,
    handle_whitelists,
)
from mailgun.handlers.tags_handler import handle_tags
from mailgun.handlers.templates_handler import handle_templates
from mailgun.handlers.users_handler import handle_users
from tests.conftest import (
    BASE_URL_V1,
    BASE_URL_V2,
    BASE_URL_V3,
    BASE_URL_V4,
    TEST_123,
    TEST_DOMAIN,
    TEST_EMAIL,
)


BASE_URL_V5 = "https://api.mailgun.net/v5"


class TestAddressValidateHandler:
    def test_with_list_name(self) -> None:
        url = {
            "base": f"{BASE_URL_V4}/address/validate",
            "keys": ["validate", "bulk"],
        }
        result = handle_address_validate(url, None, None, list_name="test_list")
        assert result == f"{BASE_URL_V4}/address/validate/bulk/test_list"

    def test_with_list_name_single_key(self) -> None:
        url = {"base": f"{BASE_URL_V4}/address/validate", "keys": ["validate"]}
        result = handle_address_validate(url, None, None, list_name="test_list")
        assert result == f"{BASE_URL_V4}/address/validate/test_list"

    def test_without_list_name_multiple_keys(self) -> None:
        url = {
            "base": f"{BASE_URL_V4}/address/validate",
            "keys": ["validate", "bulk"],
        }
        result = handle_address_validate(url, None, None)
        assert result == f"{BASE_URL_V4}/address/validate/bulk"

    def test_without_list_name_single_key(self) -> None:
        url = {"base": f"{BASE_URL_V4}/address/validate", "keys": ["validate"]}
        result = handle_address_validate(url, None, None)
        assert result == f"{BASE_URL_V4}/address/validate"


class TestBounceClassificationHandler:
    def test_bounce_classification(self) -> None:
        url = {"base": f"{BASE_URL_V2}/", "keys": ["bounce-classification", "metrics"]}
        result = handle_bounce_classification(url, None, None)
        assert result == f"{BASE_URL_V2}/bounce-classification/metrics"


class TestDefaultHandler:
    def test_builds_url_with_domain(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["messages"]}
        result = handle_default(url, TEST_DOMAIN, "get")
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/messages"

    def test_builds_url_with_keys(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["messages", "mime"]}
        result = handle_default(url, TEST_DOMAIN, "get")
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/messages/mime"

    def test_domainless_graceful_fallback(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["messages"]}
        result = handle_default(url, None, "get")
        assert result == f"{BASE_URL_V3}/messages"

    def test_handle_default_dynamic_kwargs(self) -> None:
        url = {"base": "https://api.mailgun.net/v3", "keys": ["accounts", "{subaccountId}"]}
        result = handle_default(url, domain=None, _method="GET", subaccountId="sub-1234")
        assert result == "https://api.mailgun.net/v3/accounts/sub-1234"

    def test_handle_default_implicit_domain_prepended(self) -> None:
        url = {"base": "https://api.mailgun.net/v3", "keys": ["bounces"]}
        result = handle_default(url, domain="example.com", _method="GET")
        assert result == "https://api.mailgun.net/v3/example.com/bounces"

    def test_handle_default_loop_and_empty_keys(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": []}
        assert (
            handle_default(url, domain="test.com", _method="GET")
            == "https://api.mailgun.net/v3/test.com"
        )


class TestDomainsHandler:
    def test_account_webhooks_extracts_webhook_id(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": ["webhooks"]}
        result = handle_webhooks(url, None, "GET", webhook_id="webhook-id-xyz")
        assert result == "https://api.mailgun.net/v3/webhooks/webhook-id-xyz"

    def test_account_webhooks_v1(self) -> None:
        url = {"base": f"{BASE_URL_V1}/", "keys": ["webhooks"]}
        result = handle_webhooks(url, None, "get", webhook_id="123")
        assert result == f"{BASE_URL_V1}/webhooks/123"

    def test_builds_dkim_keys_url(self) -> None:
        url = {"base": f"{BASE_URL_V1}/", "keys": ["dkim", "keys"]}
        result = handle_dkimkeys(url, None, None)
        assert result == f"{BASE_URL_V1}/dkim/keys"

    def test_builds_sending_queues_url(self) -> None:
        url = {"base": f"{BASE_URL_V3}/domains/", "keys": ["sending_queues"]}
        result = handle_sending_queues(url, TEST_DOMAIN, None)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/sending_queues"

    def test_domain_webhooks_path_traversal_prevention(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/domains/", "keys": ["webhooks"]}
        malicious_name = "../../../delete_all"
        with pytest.raises(ValueError, match="CWE-22"):
            handle_webhooks(url, "example.com", "delete", webhook_name=malicious_name)

    def test_domain_webhooks_v3_delete_fluent(self) -> None:
        url = {"base": f"{BASE_URL_V3}/domains/", "keys": ["webhooks", "clicked"]}
        result = handle_webhooks(url, TEST_DOMAIN, "delete")
        assert result == f"{BASE_URL_V3}/domains/{TEST_DOMAIN}/webhooks/clicked"

    def test_domain_webhooks_v3_post_single(self) -> None:
        url = {"base": f"{BASE_URL_V3}/domains/", "keys": ["webhooks"]}
        result = handle_webhooks(url, TEST_DOMAIN, "post", data={"id": "clicked"})
        assert result == f"{BASE_URL_V3}/domains/{TEST_DOMAIN}/webhooks"

    def test_domain_webhooks_v4_delete_bulk(self) -> None:
        url = {"base": f"{BASE_URL_V3}/domains/", "keys": ["webhooks"]}
        result = handle_webhooks(
            url,
            TEST_DOMAIN,
            "delete",
            filters={"url": "https://hook.com"},
        )
        assert result == f"{BASE_URL_V4}/domains/{TEST_DOMAIN}/webhooks"

    def test_domain_webhooks_v4_dynamic_upgrade_on_delete(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/domains/", "keys": ["webhooks"]}
        result = handle_webhooks(
            url,
            "example.com",
            "DELETE",
            filters={"url": "https://webhook.site/123"},
        )
        assert result == "https://api.mailgun.net/v4/domains/example.com/webhooks"

    def test_domain_webhooks_v4_dynamic_upgrade_on_put(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/domains/", "keys": ["webhooks"]}
        result = handle_webhooks(
            url,
            "example.com",
            "PUT",
            data={"event_types": ["delivered", "opened"]},
        )
        assert result == "https://api.mailgun.net/v4/domains/example.com/webhooks"

    def test_domain_webhooks_v4_post_multi(self) -> None:
        url = {"base": f"{BASE_URL_V3}/domains/", "keys": ["webhooks"]}
        result = handle_webhooks(
            url,
            TEST_DOMAIN,
            "post",
            data={"event_types": "clicked,opened"},
        )
        assert result == f"{BASE_URL_V4}/domains/{TEST_DOMAIN}/webhooks"

    def test_domain_webhooks_v4_put_multi(self) -> None:
        url = {"base": "https://api.mailgun.net/v4/", "keys": ["webhooks"]}
        result = handle_webhooks(
            url,
            "example.com",
            "PUT",
            data={"event_types": "clicked,opened"},
        )
        assert result == "https://api.mailgun.net/v4/example.com/webhooks"

    def test_handle_domainlist_success(self) -> None:
        url = {"base": "https://api.mailgun.net/v4/", "keys": ["domainlist"]}
        result = handle_domainlist(url, None, "GET")
        assert result == "https://api.mailgun.net/v4/domains"

    def test_handle_domains_credentials_edge_cases(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": ["credentials"]}
        res = handle_mailboxes_credentials(
            url,
            domain="test.com",
            _method="GET",
            login="user@test.com",
        )
        assert res == "https://api.mailgun.net/v3/test.com/credentials/user%40test.com"

    def test_handle_domains_empty_keys_no_domain(self) -> None:
        url = {"base": "https://api.mailgun.net/v3"}
        result = handle_domains(url, domain=None, _method="GET")
        assert result == "https://api.mailgun.net/v3"

    def test_handle_domains_missing_domain_raises_api_error_domain_verify(self) -> None:
        url = {"base": "https://api.mailgun.net/v3", "keys": ["domains", "verify"]}
        with pytest.raises(ApiError, match="Domain is missing!"):
            handle_domains(url, domain=None, _method="GET")

    def test_handle_domains_missing_domain_raises_api_error_verify(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": ["verify"]}
        with pytest.raises(ApiError, match="Domain is missing"):
            handle_domains(url, None, "GET")

    def test_handle_domains_v3_webhook_naming(self) -> None:
        url = {"base": "https://api.mailgun.net/v3", "keys": ["webhooks"]}
        result = handle_webhooks(url, domain="example.com", method="GET", webhook_name="opened")
        assert result == "https://api.mailgun.net/v3/example.com/webhooks/opened"

    def test_handle_webhooks_fluent_api_extracts_name_from_keys(self) -> None:
        url = {"base": "https://api.mailgun.net/v3", "keys": ["webhooks", "clicked"]}
        result = handle_webhooks(url, domain="example.com", method="GET")
        assert result == "https://api.mailgun.net/v3/example.com/webhooks/clicked"

    def test_requires_domain_when_keys_present(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["domains", "tracking"]}
        with pytest.raises(ApiError, match="Domain is missing"):
            handle_domains(url, None, None)

    def test_returns_base_plus_domains(self) -> None:
        url = {"base": f"{BASE_URL_V4}/", "keys": ["domainlist"]}
        result = handle_domainlist(url, None, None)
        assert result == f"{BASE_URL_V4}/domains"

    def test_verify_requires_true(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["domains"]}
        result = handle_domains(url, TEST_DOMAIN, None, verify=True)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/verify"

    def test_with_domain_and_keys(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["domains", "tracking"]}
        result = handle_domains(url, TEST_DOMAIN, None)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/tracking"

    def test_with_domain_name_kwarg_get(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["domains"]}
        result = handle_domains(url, TEST_DOMAIN, "get", domain_name="other.com")
        assert result == f"{BASE_URL_V3}/other.com"

    def test_with_login(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["credentials"]}
        result = handle_mailboxes_credentials(url, TEST_DOMAIN, None, login="user")
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/credentials/user"

    def test_with_login_kwarg(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["domains", "credentials"]}
        result = handle_domains(url, TEST_DOMAIN, None, login="test_user")
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/credentials/test_user"


class TestInboxPlacementHandler:
    def test_no_test_id_empty_keys(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": []}
        result = handle_inbox(url, None, None)
        assert result == f"{BASE_URL_V3}"

    def test_no_test_id_with_keys(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["inbox", "tests"]}
        result = handle_inbox(url, None, None)
        assert result == "https://api.mailgun.net/v3/inbox/tests"

    def test_with_test_id_and_checks_false_raises(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["inbox", "tests"]}
        with pytest.raises(ApiError, match="Checks option should be True or absent"):
            handle_inbox(url, None, None, test_id=TEST_123, checks=False)

    def test_with_test_id_and_checks_true_no_address(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["inbox", "tests"]}
        result = handle_inbox(url, None, None, test_id=TEST_123, checks=True)
        assert result == "https://api.mailgun.net/v3/inbox/tests/test-123/checks"

    def test_with_test_id_and_checks_true_with_address(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["inbox", "tests"]}
        result = handle_inbox(
            url,
            None,
            None,
            test_id=TEST_123,
            checks=True,
            address=TEST_EMAIL,
        )
        assert result == "https://api.mailgun.net/v3/inbox/tests/test-123/checks/user%40example.com"

    def test_with_test_id_and_counters_false_raises(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["inbox", "tests"]}
        with pytest.raises(ApiError, match="Counters option should be True or absent"):
            handle_inbox(url, None, None, test_id=TEST_123, counters=False)

    def test_with_test_id_and_counters_true(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["inbox", "tests"]}
        result = handle_inbox(url, None, None, test_id=TEST_123, counters=True)
        assert result == "https://api.mailgun.net/v3/inbox/tests/test-123/counters"

    def test_with_test_id_only(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["inbox", "tests"]}
        result = handle_inbox(url, None, None, test_id=TEST_123)
        assert result == "https://api.mailgun.net/v3/inbox/tests/test-123"


class TestIpPoolsHandler:
    def test_ippools_default(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["ip_pools"]}
        assert handle_ippools(url, None, None) == f"{BASE_URL_V3}/ip_pools"

    def test_ippools_ips_json(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["ip_pools", "ips.json"]}
        result = handle_ippools(url, None, None, pool_id="pool1")
        assert result == f"{BASE_URL_V3}/ip_pools/ips.json/pool1"

    def test_ippools_with_ip(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["ip_pools"]}
        result = handle_ippools(url, None, None, pool_id="pool1", ip="1.1.1.1")
        assert result == f"{BASE_URL_V3}/ip_pools/pool1/ips/1.1.1.1"

    def test_ippools_with_pool_id(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["ip_pools"]}
        result = handle_ippools(url, None, None, pool_id="pool1")
        assert result == f"{BASE_URL_V3}/ip_pools/pool1"


class TestIpsHandler:
    def test_base_without_trailing_slash(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["ips"]}
        result = handle_ips(url, None, None)
        assert result == f"{BASE_URL_V3}/ips"

    def test_with_ip_kwarg(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["ips"]}
        result = handle_ips(url, None, None, ip="1.2.3.4")
        assert result == f"{BASE_URL_V3}/ips/1.2.3.4"


class TestKeysHandler:
    def test_keys_default(self) -> None:
        url = {"base": f"{BASE_URL_V1}/", "keys": ["keys"]}
        assert handle_keys(url, None, None) == f"{BASE_URL_V1}/keys"

    def test_keys_with_id(self) -> None:
        url = {"base": f"{BASE_URL_V1}/", "keys": ["keys"]}
        assert handle_keys(url, None, None, key_id="123") == f"{BASE_URL_V1}/keys/123"


class TestMailingListsHandler:
    def test_lists_default(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["lists"]}
        assert handle_lists(url, None, None) == f"{BASE_URL_V3}/lists"

    def test_lists_member_address(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["lists", "members"]}
        result = handle_lists(
            url,
            None,
            None,
            address="dev@test",
            member_address="usr@test",
        )
        assert result == f"{BASE_URL_V3}/lists/dev%40test/members/usr%40test"

    def test_lists_members(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["lists", "members"]}
        result = handle_lists(url, None, None, address="dev@test")
        assert result == f"{BASE_URL_V3}/lists/dev%40test/members"

    def test_lists_multiple(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["lists"]}
        result = handle_lists(url, None, None, address="dev@test", multiple=True)
        assert result == f"{BASE_URL_V3}/lists/dev%40test/members.json"

    def test_lists_validate(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["lists"]}
        result = handle_lists(url, None, None, address="dev@test", validate=True)
        assert result == f"{BASE_URL_V3}/lists/dev%40test/validate"


class TestMessagesHandler:
    def test_with_invalid_storage_url_raises_ssrf_error(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["resendmessage"]}
        malicious_url = "https://attacker.com/steal-key"
        with pytest.raises(ValueError, match="CWE-918"):
            handle_resend_message(url, None, None, storage_url=malicious_url)

    def test_with_valid_storage_url_returns_str(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["resendmessage"]}
        valid_storage_url = "https://api.mailgun.net/v3/domains/test/messages/123"
        result = handle_resend_message(url, None, None, storage_url=valid_storage_url)
        assert result == valid_storage_url

    def test_without_storage_url_raises_api_error(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["resendmessage"]}
        with pytest.raises(ApiError, match="Storage url is required"):
            handle_resend_message(url, None, None)


class TestMetricsHandler:
    def test_metrics_default(self) -> None:
        url = {"base": f"{BASE_URL_V1}/", "keys": ["tags"]}
        assert handle_metrics(url, None, None) == f"{BASE_URL_V1}/tags"

    def test_metrics_limits(self) -> None:
        url = {"base": f"{BASE_URL_V1}/", "keys": ["tags"]}
        result = handle_metrics(url, None, None, tags=True, limits="limits")
        assert result == f"{BASE_URL_V1}/tags/limits"

    def test_metrics_usage(self) -> None:
        url = {"base": f"{BASE_URL_V1}/", "keys": ["tags"]}
        result = handle_metrics(url, None, None, usage="stats")
        assert result == f"{BASE_URL_V1}/stats/tags"


class TestRoutesHandler:
    def test_routes_default(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["routes"]}
        assert handle_routes(url, None, None) == f"{BASE_URL_V3}/routes"

    def test_routes_with_id(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["routes"]}
        assert handle_routes(url, None, None, route_id="123") == f"{BASE_URL_V3}/routes/123"


class TestSuppressionsHandler:
    def test_bounces_with_bounce_address(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["bounces"]}
        result = handle_bounces(url, TEST_DOMAIN, None, bounce_address=TEST_EMAIL)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/bounces/{TEST_EMAIL}"

    def test_bounces_with_domain(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["bounces"]}
        result = handle_bounces(url, TEST_DOMAIN, None)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/bounces"

    def test_complaints_with_complaint_address(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["complaints"]}
        result = handle_complaints(url, TEST_DOMAIN, None, complaint_address=TEST_EMAIL)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/complaints/{TEST_EMAIL}"

    def test_unsubscribes_with_unsubscribe_address(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["unsubscribes"]}
        result = handle_unsubscribes(url, TEST_DOMAIN, None, unsubscribe_address=TEST_EMAIL)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/unsubscribes/{TEST_EMAIL}"

    def test_whitelists_with_domain(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["whitelists"]}
        result = handle_whitelists(url, TEST_DOMAIN, None)
        expected_url = f"{BASE_URL_V3}/{TEST_DOMAIN}/whitelists"
        assert result == expected_url
        parsed = urlparse(result)
        assert parsed.path == f"/v3/{TEST_DOMAIN}/whitelists"


class TestTagsHandler:
    def test_builds_tags_url_with_domain(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["tags"]}
        result = handle_tags(url, TEST_DOMAIN, None)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/tags"

    def test_with_tag_name_kwarg(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["tags"]}
        result = handle_tags(url, TEST_DOMAIN, None, tag_name="promo")
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/tags/promo"


class TestTemplatesHandler:
    def test_account_templates_forces_v4(self) -> None:
        url = {"base": f"{BASE_URL_V3}/", "keys": ["templates"]}
        result = handle_templates(url, None, None)
        assert result == f"{BASE_URL_V4}/templates"

    def test_domain_templates_forces_v3(self) -> None:
        url = {"base": f"{BASE_URL_V4}/", "keys": ["templates"]}
        result = handle_templates(url, TEST_DOMAIN, None)
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/templates"

    def test_handle_templates_version_switch_missing_template(self) -> None:
        url = {"base": "https://api.mailgun.net/v3/", "keys": ["templates"]}
        result = handle_templates(url, domain="test.com", _method="GET")
        assert result == "https://api.mailgun.net/v3/test.com/templates"

    def test_template_name(self) -> None:
        url = {"base": f"{BASE_URL_V4}/", "keys": ["templates"]}
        result = handle_templates(url, TEST_DOMAIN, None, template_name="promo")
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/templates/promo"

    def test_template_tag_and_copy(self) -> None:
        url = {"base": f"{BASE_URL_V4}/", "keys": ["templates"]}
        result = handle_templates(
            url,
            TEST_DOMAIN,
            None,
            template_name="promo",
            versions=True,
            tag="v1",
            copy=True,
            new_tag="v2",
        )
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/templates/promo/versions/v1/copy/v2"

    def test_template_versions(self) -> None:
        url = {"base": f"{BASE_URL_V4}/", "keys": ["templates"]}
        result = handle_templates(
            url,
            TEST_DOMAIN,
            None,
            template_name="promo",
            versions=True,
        )
        assert result == f"{BASE_URL_V3}/{TEST_DOMAIN}/templates/promo/versions"

    def test_template_versions_false_raises_error(self) -> None:
        url = {"base": f"{BASE_URL_V4}/", "keys": ["templates"]}
        with pytest.raises(ApiError, match="Versions should be True or absent"):
            handle_templates(url, TEST_DOMAIN, None, template_name="promo", versions=False)


class TestUsersHandler:
    def test_users_default(self) -> None:
        url = {"base": f"{BASE_URL_V5}/", "keys": ["users"]}
        assert handle_users(url, None, None) == f"{BASE_URL_V5}/users"

    def test_users_me_via_user_id(self) -> None:
        url = {"base": f"{BASE_URL_V5}/", "keys": ["users"]}
        assert handle_users(url, None, None, user_id="me") == f"{BASE_URL_V5}/users/me"

    def test_users_me_via_keys(self) -> None:
        url = {"base": f"{BASE_URL_V5}/", "keys": ["users", "me"]}
        assert handle_users(url, None, None) == f"{BASE_URL_V5}/users/me"

    def test_users_specific_id(self) -> None:
        url = {"base": f"{BASE_URL_V5}/", "keys": ["users"]}
        assert handle_users(url, None, None, user_id="123") == f"{BASE_URL_V5}/users/123"
