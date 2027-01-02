"""The exact model and effort (Brian, 2027-01-01), from the page to what leaves the M14. Made-up data only."""
import pytest

from scribe_bot.ai import costs, prices, providers, router
from test_web_ai_wiring import env  # noqa: F401


def test_every_model_on_offer_has_a_price():
    assert all(m in prices.PRICES for models in router.CHOICES.values() for m, _ in models)
    assert set(router.THINKING_ROOM) == set(costs.EFFORT_FACTOR) == set(router.EFFORT_NAMES) == set(router.CLAUDE_EFFORTS)


def test_his_pick_goes_first_and_ready_made_choices_still_work(conn):  # noqa: F811
    assert router.task_config(conn, "extract")["chain"] == [router.SONNET]
    router.set_pick(conn, "extract", "claude-opus-5-6", "high")
    assert router.task_config(conn, "extract")["chain"] == [["anthropic", "claude-opus-5-6", "high"]]
    router.set_profile(conn, "quality_mix")
    assert router.task_config(conn, "extract")["chain"] == [["anthropic", "claude-opus-5-6", "high"], router.ARGON, router.SOL]
    assert router.names_chain(conn)[0] == router.HAIKU, "the short names keep their own model"
    router.set_pick(conn, "names", "claude-sonnet-5-6", "low")
    assert router.names_chain(conn)[0] == ["anthropic", "claude-sonnet-5-6", "low"]
    router.clear_pick(conn, "extract")
    assert router.task_config(conn, "extract")["chain"][0] == router.SONNET


def test_an_effort_the_company_does_not_have_is_never_kept(conn):  # noqa: F811
    router.set_pick(conn, "extract", "gpt-6.1-sol", "max")
    assert router.pick(conn, "extract")["effort"] == "medium"
    router.set_pick(conn, "extract", "gemini-4-argon", "high")
    assert router.pick(conn, "extract")["effort"] is None
    with pytest.raises(ValueError):
        router.set_pick(conn, "extract", "claude-sonnet-9", "low")
    for broken in ("{", "[]", '{"provider": "anthropic"}', '{"provider": "anthropic", "model": "gone"}'):
        conn.execute("UPDATE setting SET value = ? WHERE key = 'ai_pick:extract'", (broken,))
        assert router.pick(conn, "extract") is None


def test_the_effort_reaches_the_provider_with_room_to_think(conn):  # noqa: F811
    got = {}

    class Listens:
        def call(self, model, system, user, max_tokens=16000, effort=None):
            got.update(model=model, max_tokens=max_tokens, effort=effort)
            return providers.Result("ok", 10, 5, "end_turn", 0.1, model)
    router.set_pick(conn, "extract", "claude-opus-5-6", "xhigh")
    router.run(conn, "extract", "s", "u", sent_summary="test", factory=lambda a: Listens(), max_tokens=6000)
    assert got == {"model": "claude-opus-5-6", "max_tokens": 22000, "effort": "xhigh"}
    assert costs.estimate("claude-opus-5-6", "s", "u", effort="max")["cost_usd"] > costs.estimate("claude-opus-5-6", "s", "u")["cost_usd"]


class Store:
    def get(self, _):
        return "made-up"


@pytest.mark.parametrize("model", [m for m, _ in router.CHOICES["anthropic"]])
def test_litellm_really_sends_the_effort(model):
    """It dropped it without a word for every model it didn't know."""
    lib = providers.load_litellm()
    if lib is None:
        pytest.skip("LiteLLM is not installed here")
    from litellm.llms.anthropic.chat.transformation import AnthropicConfig
    options = lib.get_optional_params(model=model, custom_llm_provider="anthropic", max_tokens=9, output_config={"effort": "max"})
    body = AnthropicConfig().transform_request(model=model, messages=[{"role": "user", "content": "x"}], optional_params=options,
                                               litellm_params={}, headers={})
    assert body["output_config"] == {"effort": "max"}


def test_each_company_gets_the_effort_in_its_own_words():
    seen = []

    def completion(**k):
        seen.append({x: k[x] for x in ("output_config", "reasoning_effort") if x in k})
        raise RuntimeError("no call in a test")
    for company, effort in (("anthropic", "low"), ("openai", "high"), ("anthropic", None)):
        with pytest.raises(providers.ProviderError):
            providers.LiteLLM(company, "scribe-bot.x", Store(), completion).call("m", "s", "u", effort=effort)
    assert seen == [{"output_config": {"effort": "low"}}, {"reasoning_effort": "high"}, {}]


def test_the_page(env):  # noqa: F811
    client, conn, _ = env   # noqa: F811

    def send(**d):
        return client.post("/settings/ai-pick", data={"job": "extract", "provider": "anthropic", "model": "claude-sonnet-5-6", **d})
    page = client.get("/settings/ai").text
    assert "Notes, tasks and people of a talk" in page and "Opus 5.6" in page and "Ready-made choices" in page
    send(effort="xhigh")
    page = client.get("/settings/ai").text
    assert '<option value="claude-sonnet-5-6" selected>' in page and '<option value="xhigh" selected>Extra high' in page
    send(provider="openai", effort="xhigh")   # another company: its first model, an effort it has
    assert router.pick(conn, "extract") == {"provider": "openai", "model": "gpt-6.1-sol", "effort": "medium"}
    client.post("/settings/profile", data={"profile": "quality_mix", "keep": "1"})
    assert router.pick(conn, "extract") and router.falls_back(conn)
    send(effort="low")
    assert router.falls_back(conn), "a new model doesn't switch the second company off"
    client.post("/settings/profile", data={"profile": "all_claude"})
    assert router.pick(conn, "extract") is None
    assert send(provider="nobody").status_code == 400 and send(job="nothing").status_code == 400
