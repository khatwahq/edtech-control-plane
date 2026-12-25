"""The fourth provider: nowhere until the service names it, then everywhere like the other feedback providers."""

from __future__ import annotations

import pytest

from aireviewer.models import AiProviderBudget
from tests.rbac.conftest import sign_in

from .conftest import API
from .test_providers import LIST, provider, shown
from .test_wallets import USD, spent

pytestmark = pytest.mark.django_db
WALLETS = f"{API}wallets/"
IDS = ["azure_speech", "anthropic", "deepseek"]


def ids(actor, path) -> list[str]:
    return [row["id"] for row in actor.get(path).json()["providers"]]


@pytest.fixture
def keeper(clock):
    held = dict.fromkeys(("aireviewer.view", "aireviewer.manage", "aireviewer.costs"), "all")
    return sign_in(clock, "keeper@example.test", held)


def test_it_is_not_shown_before_the_service_names_it(fake, keeper):
    fake.providers = [provider(name) for name in IDS]
    spent(fake, 0)
    fake.spend["providers"] = [row for row in fake.spend["providers"] if row["id"] != "openai"]
    assert ids(keeper, LIST) == ids(keeper, WALLETS) == IDS


def test_once_named_it_has_a_row_a_budget_and_a_wallet(fake, keeper, clock):
    fake.providers = [provider(name) for name in (*IDS, "openai")]
    spent(fake, 5 * USD, {0: USD}, name="openai")
    assert ids(keeper, LIST) == ids(keeper, WALLETS) == [*IDS, "openai"]
    keeper.step_up(clock, "aireviewer.tenant")
    assert keeper.send("patch", f"{LIST}openai/", {"budget_micro": USD, "version": 0}).status_code == 200
    assert shown(keeper, "openai")["budget_micro"] == USD
    keeper.step_up(clock, "aireviewer.tenant")
    made = keeper.send("post", f"{WALLETS}openai/reconcile/", {"balance_micro": 9 * USD, "version": 0})
    assert made.status_code == 201, made.content
    row = keeper.get(WALLETS).json()["providers"][-1]
    assert (row["prepaid"], row["remaining_micro"]) == (True, 9 * USD)


def test_one_with_a_budget_stays_when_the_service_no_longer_names_it(fake, keeper):
    fake.providers = [provider(name) for name in IDS]
    AiProviderBudget.objects.create(provider="openai", version=1, budget_micro=5, created_by=keeper.user)
    assert ids(keeper, LIST) == [*IDS, "openai"]


@pytest.mark.parametrize(("name", "openai"), [("openai", 7), ("a_newer_one", 0)])
def test_its_cost_and_an_unknown_ones_are_in_the_money(fake, keeper, name, openai):
    cost = fake.add_cost(fake.add_tenant("bluebird"), speech=100, anthropic=10)
    cost["feedback"].append({"provider": name, "micro_usd": 7})
    cost["cost_micro_usd"] += 7
    total = keeper.get(f"{API}money/").json()["totals"]
    assert (total["llm_micro"], total["provider_micro"]) == (17, 117)
    assert total["llm"] == {"anthropic_micro": 10, "deepseek_micro": 0, "openai_micro": openai}
