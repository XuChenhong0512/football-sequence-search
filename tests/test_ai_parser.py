"""Model proposals are untrusted; no test requires a key or contacts a provider."""

import json

import httpx
import pytest

from football_sequence_search.ai_parser import InterpretationError, interpret_question
from football_sequence_search.domain import MatchPlayer
from football_sequence_search.model_client import (
    DEFAULT_MODEL, DEFAULT_OPENROUTER_MODEL, MockModelClient, OpenAIModelClient,
    OpenRouterModelClient, configured_client, offline_examples,
)
from football_sequence_search.query import SHOT_OUTCOMES


TEAMS = {779: "Argentina", 771: "France"}
SHOT = {"action": "shot", "zone": None, "point": None}
PORTUGAL_SPAIN = {780: "Portugal", 772: "Spain"}
RONALDO = MatchPlayer(5207, "Cristiano Ronaldo dos Santos Aveiro", 780)
RAMOS = MatchPlayer(5201, "Sergio Ramos García", 772)
COSTA = MatchPlayer(5198, "Diego da Silva Costa", 772)
JOAO_MARIO = MatchPlayer(4272, "João Mário Naval da Costa Eduardo", 780)
NACHO = MatchPlayer(5202, "José Ignacio Fernández Iglesias", 772)
MONREAL = MatchPlayer(3498, "Ignacio Monreal Eraso", 772)
RONALDO_QUESTION = "Show me all of Cristiano Ronaldo’s goals in this match"
COSTA_QUESTION = "Show me all of Diego Costa’s goals in this match"
COSTA_SURNAME_QUESTION = "Show me all of Costa’s goals in this match"


def ready(**overrides):
    return {"status": "ready", "team": "ARG", "steps": [SHOT], "max_duration_ms": None, "reason": None, **overrides}


class FixedReply:
    def __init__(self, text):
        self.text = text

    def propose(self, question, team_names):
        return self.text


def interpret(raw, question="Show shots by Argentina."):
    return interpret_question(question, TEAMS, FixedReply(json.dumps(raw)))


def test_mock_either_alias_and_no_time_bound():
    question = "Show shots by either team."
    assert question in offline_examples(tuple(TEAMS.values()))
    result = interpret_question(question, TEAMS, MockModelClient())
    assert result.status == "ready"
    assert result.query.to_dict() == {
        "team_id": None, "steps": [SHOT], "max_duration_ms": None, "same_official_possession": True,
    }
    assert interpret(ready(team="Les Bleus", max_duration_ms=0), "Shots by France.").query.team_id == 771
    assert interpret(ready(max_duration_ms=0)).query.max_duration_ms == 0
    assert interpret(ready(team="Argentina"), "Show ARG shots.").query.team_id == 779
    assert interpret(ready(team="France"), "Show shots by the away team.").query.team_id == 771
    assert interpret(ready(team="home side"), "找主队的射门").query.team_id == 779


@pytest.mark.parametrize(("team", "question"), [
    ("Brazil", "Show shots by Brazil."), ("France", "Show Argentina carries."),
    (None, "Show shots by ARG."), ("", "Show shots by Argentina."),
    ("ARG", "Show shots on target."), ("France", "Show shots."),
    (None, "Show Polish shots."), ("Argentina", "Show shots by either team, Argentina or France."),
])
def test_model_cannot_choose_a_foreign_or_ungrounded_team(team, question):
    result = interpret(ready(team=team), question)
    assert result.status == "clarify" and result.query is None


def test_ambiguous_catalog_alias_asks_for_clarification():
    result = interpret_question("Show ARG shots.", {1: "Argentina", 2: "ARG"}, FixedReply(json.dumps(ready())))
    assert result.status == "clarify" and result.query is None


@pytest.mark.parametrize("value", [
    {"status": "ready", "results": [{"match_id": 1}]},
    ready(team_id=779), ready(team=779), ready(match_id=3869685), ready(reason="actions"),
    ready(steps=[]), ready(steps=[SHOT] * 6), ready(steps=[dict(SHOT, zone="penalty_box", point="start")]),
    ready(steps=[dict(SHOT, zone="left_channel")]), ready(steps=[dict(SHOT, action="goal")]),
    ready(max_duration_ms=-1), ready(max_duration_ms=True), ready(max_duration_ms=10**25),
    ready(status="clarify", reason="team"), ready(status="unsupported", team=None, steps=[], reason="made up"),
])
def test_malformed_or_out_of_contract_proposals_never_become_queries(value):
    with pytest.raises(InterpretationError):
        interpret(value)


def test_shot_without_zone_rejects_a_point_after_a_zoned_pass():
    steps = [
        {"action": "pass", "zone": "left_channel", "point": "end"},
        dict(SHOT, point="start"),
    ]
    proposal = ready(team="France", steps=steps, max_duration_ms=8000)
    with pytest.raises(InterpretationError, match="must be null when zone is null"):
        interpret(proposal, "Find passes by France into the left channel followed by a shot within 8 seconds.")


@pytest.mark.parametrize("text", ["not JSON", "null", '{"status":"ready","status":"clarify"}', '[]'])
def test_invalid_json_shape(text):
    with pytest.raises(InterpretationError):
        interpret_question("Show shots.", TEAMS, FixedReply(text))


@pytest.mark.parametrize("question", ["   ", "A" * 1201])
def test_invalid_question_is_rejected_before_calling_a_client(question):
    with pytest.raises(InterpretationError, match="characters"):
        interpret_question(question, TEAMS, None)


def test_mock_sets_clarification_and_unsupported_apart_from_unlisted_questions(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "offline-test-only")
    mock = configured_client("mock")
    assert isinstance(mock, MockModelClient)
    for text, status in (("Find dangerous attacks.", "clarify"),
                         ("Show how the formation of all 22 players changed.", "unsupported")):
        outcome = interpret_question(text, TEAMS, mock)
        assert outcome.status == status and outcome.message and outcome.query is None
    with pytest.raises(InterpretationError, match="Offline demo"):
        interpret_question("Something else entirely", TEAMS, mock)
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(InterpretationError, match="OPENAI_API_KEY"):
        configured_client("openai")
    with pytest.raises(InterpretationError, match="FOOTBALL_AI_MODE"):
        configured_client("typo")


def test_openrouter_requires_its_own_key_and_selects_its_model(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "offline-openai")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("FOOTBALL_AI_MODEL", raising=False)
    with pytest.raises(InterpretationError, match="OPENROUTER_API_KEY"):
        configured_client("openrouter")

    monkeypatch.setenv("OPENROUTER_API_KEY", "offline-openrouter")
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(InterpretationError, match="OPENAI_API_KEY"):
        configured_client("openai")
    client = configured_client("openrouter")
    assert isinstance(client, OpenRouterModelClient) and client.model == DEFAULT_OPENROUTER_MODEL
    monkeypatch.setenv("FOOTBALL_AI_MODEL", "test/alternate-model")
    assert configured_client("openrouter").model == "test/alternate-model"


def response_body(part):
    return {"status": "completed", "output": [
        {"type": "reasoning"}, {"type": "message", "role": "assistant", "content": [part]},
    ]}


def test_openai_request_and_response_on_mock_transport():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json=response_body({"type": "output_text", "text": json.dumps(ready())}))

    client = OpenAIModelClient("offline-test-only", DEFAULT_MODEL, transport=httpx.MockTransport(handler))
    result = interpret_question("Show Argentina shots.", TEAMS, client)
    assert result.query.team_id == 779 and result.query.steps[0].action == "shot"
    assert len(captured) == 1
    request = captured[0]
    assert str(request.url) == "https://api.openai.com/v1/responses"
    assert request.headers["Authorization"] == "Bearer offline-test-only"
    body = json.loads(request.content)
    assert body["model"] == DEFAULT_MODEL and body["store"] is False
    assert body["max_output_tokens"] > 0 and body["text"]["format"]["strict"] is True
    scope = json.loads(body["input"])
    assert set(scope) == {"question", "teams"} and scope["question"] == "Show Argentina shots."
    assert [team["name"] for team in scope["teams"]] == list(TEAMS.values())
    assert all(set(team) == {"name", "aliases"} for team in scope["teams"])


@pytest.mark.parametrize(("status", "body", "message"), [
    (401, {"error": "example private details"}, "access"),
    (429, {}, "quota"),
    (503, {}, "503"),
    (200, {"status": "incomplete", "output": []}, "incomplete"),
    (200, response_body({"type": "refusal", "refusal": "refused"}), "declined"),
    (200, {"status": "completed", "output": [{"type": "tool_call"}]}, "unexpected"),
    (200, {"status": "completed", "output": []}, "single proposal"),
])
def test_openai_errors_use_actionable_messages(status, body, message):
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    client = OpenAIModelClient("offline-test-only", DEFAULT_MODEL, transport=transport)
    with pytest.raises(InterpretationError, match=message) as error:
        interpret_question("Show shots.", TEAMS, client)
    assert "private details" not in str(error.value)


def test_openai_timeout_is_recoverable():
    def delayed(request):
        raise httpx.ReadTimeout("test only", request=request)

    client = OpenAIModelClient("offline-test-only", DEFAULT_MODEL, transport=httpx.MockTransport(delayed))
    with pytest.raises(InterpretationError, match="timed out"):
        interpret_question("Show shots.", TEAMS, client)


def _chat_body(proposal, *, finish_reason="stop"):
    return {"choices": [{
        "finish_reason": finish_reason,
        "message": {"role": "assistant", "content": json.dumps(proposal)},
    }]}


def test_openrouter_request_schema_and_chinese_query_on_mock_transport():
    question = "找法国把球传到左路后射门的回合，从传球开始到射门开始最多 8 秒。"
    steps = [{"action": "pass", "zone": "left_channel", "point": "end"}, SHOT]
    proposal = ready(team="法国", steps=steps, max_duration_ms=8000)

    def handler(request):
        assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer offline-openrouter"
        body = json.loads(request.content)
        assert body["model"] == DEFAULT_OPENROUTER_MODEL
        assert body["provider"]["require_parameters"] is True
        response_format = body["response_format"]
        assert response_format["type"] == "json_schema"
        schema = response_format["json_schema"]
        assert schema["strict"] is True
        assert schema["schema"]["additionalProperties"] is False
        assert set(schema["schema"]["required"]) == set(proposal)

        step_schemas = schema["schema"]["properties"]["steps"]["items"]["anyOf"]
        assert len(step_schemas) == 2
        for step_schema in step_schemas:
            assert step_schema["type"] == "object" and step_schema["additionalProperties"] is False
        assert set(step_schema["required"]) == {"action", "zone", "point", "player_id", "shot_outcome"}
        fields = {step["properties"]["zone"]["type"]: step["properties"] for step in step_schemas}
        assert set(fields) == {"null", "string"}
        assert fields["null"]["zone"] == fields["null"]["point"] == {"type": "null"}
        assert fields["string"]["zone"] == {
            "type": "string", "enum": ["left_channel", "center_channel", "right_channel"],
        }
        assert fields["string"]["point"] == {"type": "string", "enum": ["start", "end"]}
        assert fields["null"]["action"] == fields["string"]["action"]
        for step_fields in fields.values():
            assert step_fields["player_id"] == {"type": ["integer", "null"]}
            assert step_fields["shot_outcome"] == {"type": ["string", "null"], "enum": [*SHOT_OUTCOMES, None]}

        instructions, input_message = body["messages"]
        assert instructions["role"] == "system" and input_message["role"] == "user"
        scope = json.loads(input_message["content"])
        assert set(scope) == {"question", "teams"} and scope["question"] == question
        assert [team["name"] for team in scope["teams"]] == list(TEAMS.values())
        assert "法国" in scope["teams"][1]["aliases"]
        return httpx.Response(200, json=_chat_body(proposal))

    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(handler))
    result = interpret_question(question, TEAMS, client)
    assert result.status == "ready"
    assert result.query.to_dict() == {
        "team_id": 771, "steps": steps, "max_duration_ms": 8000, "same_official_possession": True,
    }


@pytest.mark.parametrize("model_team", [None, "Portugal"])
def test_openrouter_resolves_ronaldo_goals_using_the_selected_match_players(model_team):
    step = dict(SHOT, player_id=RONALDO.player_id, shot_outcome="Goal")
    proposal = ready(team=model_team, steps=[step])

    def handler(request):
        context = json.loads(json.loads(request.content)["messages"][1]["content"])
        assert set(context) == {"question", "teams", "players"}
        assert context["question"] == RONALDO_QUESTION
        assert [(entry["player_id"], entry["name"]) for entry in context["players"]] == [
            (player.player_id, player.name) for player in (RONALDO, RAMOS)
        ]
        assert "Cristiano Ronaldo" in context["players"][0]["aliases"]
        assert "Sergio Ramos" in context["players"][1]["aliases"]
        return httpx.Response(200, json=_chat_body(proposal))

    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(handler))
    players = {player.player_id: player for player in (RONALDO, RAMOS)}
    result = interpret_question(RONALDO_QUESTION, PORTUGAL_SPAIN, client, players=players)
    assert result.status == "ready"
    assert result.query.to_dict() == {
        "team_id": 780, "steps": [step], "max_duration_ms": None, "same_official_possession": True,
    }


def test_openrouter_resolves_diego_costa_without_using_the_shared_surname():
    step = dict(SHOT, player_id=COSTA.player_id, shot_outcome="Goal")

    def handler(request):
        context = json.loads(json.loads(request.content)["messages"][1]["content"])
        roster = {entry["player_id"]: entry for entry in context["players"]}
        assert context["question"] == COSTA_QUESTION
        assert roster[COSTA.player_id]["name"] == "Diego da Silva Costa"
        assert "Diego Costa" in roster[COSTA.player_id]["aliases"]
        assert "Diego Costa" not in roster[JOAO_MARIO.player_id].get("aliases", ())
        return httpx.Response(200, json=_chat_body(ready(team=None, steps=[step])))

    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(handler))
    players = {player.player_id: player for player in (COSTA, JOAO_MARIO, NACHO)}
    result = interpret_question(COSTA_QUESTION, PORTUGAL_SPAIN, client, players=players)
    assert result.status == "ready"
    assert result.query.to_dict() == {
        "team_id": 772, "steps": [step], "max_duration_ms": None, "same_official_possession": True,
    }


def test_costa_alias_rejects_the_wrong_model_id():
    proposal = ready(team=None, steps=[dict(SHOT, player_id=JOAO_MARIO.player_id, shot_outcome="Goal")])
    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200, json=_chat_body(proposal))))
    players = {player.player_id: player for player in (COSTA, JOAO_MARIO, NACHO)}
    result = interpret_question(COSTA_QUESTION, PORTUGAL_SPAIN, client, players=players)
    assert result.status == "clarify" and result.query is None


@pytest.mark.parametrize("selected_player", [COSTA, JOAO_MARIO])
def test_costa_clarification_resumes_the_original_question_for_the_selected_player(selected_player):
    players = {player.player_id: player for player in (COSTA, JOAO_MARIO, NACHO)}
    step = dict(SHOT, player_id=selected_player.player_id, shot_outcome="Goal")
    calls = []

    def handler(request):
        messages = json.loads(request.content)["messages"]
        context = json.loads(messages[1]["content"])
        calls.append(context)
        assert context["question"] == f"Show me all of {selected_player.name}’s goals in this match"
        assert context["player_selections"] == [{"reference": "costa", "player_id": selected_player.player_id}]
        return httpx.Response(200, json=_chat_body(ready(team=None, steps=[step])))

    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(handler))
    clarification = interpret_question(COSTA_SURNAME_QUESTION, PORTUGAL_SPAIN, client, players=players)
    assert clarification.status == "clarify" and clarification.query is None
    assert "Costa" in clarification.message
    assert clarification.player_reference == "costa"
    assert clarification.player_options == (COSTA, JOAO_MARIO)
    assert calls == []

    result = interpret_question(COSTA_SURNAME_QUESTION, PORTUGAL_SPAIN, client, players=players,
                                player_selections={clarification.player_reference: selected_player.player_id})
    assert len(calls) == 1
    assert result.status == "ready"
    assert result.query.to_dict() == {
        "team_id": selected_player.team_id, "steps": [step],
        "max_duration_ms": None, "same_official_possession": True,
    }


@pytest.mark.parametrize(("question", "selections"), [
    (COSTA_SURNAME_QUESTION, {"costa": NACHO.player_id}),
    (COSTA_SURNAME_QUESTION, {"costa": 999999}),
    (COSTA_SURNAME_QUESTION, {"nacho": COSTA.player_id}),
    (COSTA_QUESTION, {"costa": COSTA.player_id}),
])
def test_player_choice_must_belong_to_an_ambiguity_in_the_submitted_question(question, selections):
    players = {player.player_id: player for player in (COSTA, JOAO_MARIO, NACHO)}
    with pytest.raises(InterpretationError, match="player choice does not match"):
        interpret_question(question, PORTUGAL_SPAIN, None, players=players, player_selections=selections)


@pytest.mark.parametrize("proposal_step", [
    dict(SHOT, player_id=JOAO_MARIO.player_id, shot_outcome="Goal"),
    dict(SHOT, shot_outcome="Goal"),
    dict(SHOT, player_id=COSTA.player_id),
])
def test_provider_cannot_override_or_drop_a_selected_player_or_goal(proposal_step):
    proposal = ready(team=None, steps=[proposal_step])
    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200, json=_chat_body(proposal))))
    players = {player.player_id: player for player in (COSTA, JOAO_MARIO)}
    result = interpret_question(COSTA_SURNAME_QUESTION, PORTUGAL_SPAIN, client, players=players,
                                player_selections={"costa": COSTA.player_id})
    assert result.status == "clarify" and result.query is None
    assert not result.player_options


def test_distinct_ambiguous_names_can_be_resolved_in_sequence():
    question = "Show a pass by Costa followed by a carry by Costa and a shot by Silva within 8 seconds."
    other_silva = MatchPlayer(900002, "Manuel Silva", 772)
    players = {player.player_id: player for player in (COSTA, JOAO_MARIO, other_silva)}
    first = interpret_question(question, PORTUGAL_SPAIN, None, players=players)
    assert first.player_reference == "costa"
    second = interpret_question(question, PORTUGAL_SPAIN, None, players=players,
                                player_selections={"costa": COSTA.player_id})
    assert second.player_reference == "silva"
    assert set(second.player_options) == {COSTA, other_silva}
    steps = [dict(SHOT, action="pass", player_id=COSTA.player_id),
             dict(SHOT, action="carry", player_id=COSTA.player_id),
             dict(SHOT, player_id=other_silva.player_id)]

    def handler(request):
        context = json.loads(json.loads(request.content)["messages"][1]["content"])
        assert context["question"] == (
            f"Show a pass by {COSTA.name} followed by a carry by {COSTA.name} "
            f"and a shot by {other_silva.name} within 8 seconds."
        )
        assert context["player_selections"] == [
            {"reference": "costa", "player_id": COSTA.player_id},
            {"reference": "silva", "player_id": other_silva.player_id},
        ]
        return httpx.Response(200, json=_chat_body(ready(team=None, steps=steps, max_duration_ms=8000)))

    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(handler))
    result = interpret_question(question, PORTUGAL_SPAIN, client, players=players,
                                player_selections={"costa": COSTA.player_id, "silva": other_silva.player_id})
    assert result.status == "ready"
    assert result.query.to_dict() == {
        "team_id": 772, "steps": steps, "max_duration_ms": 8000, "same_official_possession": True,
    }


def test_selected_name_rewrites_only_the_ambiguous_span_with_a_decomposed_accent():
    question = "Find a pass by Diego Costa, then Costa\u0301’s goal within 8 seconds."
    players = {player.player_id: player for player in (COSTA, JOAO_MARIO)}
    steps = [dict(SHOT, action="pass", player_id=COSTA.player_id),
             dict(SHOT, player_id=COSTA.player_id, shot_outcome="Goal")]

    def handler(request):
        context = json.loads(json.loads(request.content)["messages"][1]["content"])
        assert context["question"] == "Find a pass by Diego Costa, then Diego da Silva Costa’s goal within 8 seconds."
        assert context["player_selections"] == [{"reference": "costa", "player_id": COSTA.player_id}]
        return httpx.Response(200, json=_chat_body(ready(team=None, steps=steps, max_duration_ms=8000)))

    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(handler))
    result = interpret_question(question, PORTUGAL_SPAIN, client, players=players,
                                player_selections={"costa": COSTA.player_id})
    assert result.status == "ready"
    assert result.query.to_dict()["steps"] == steps


@pytest.mark.parametrize(("name", "query_name"), [
    ("Lionel Andrés Messi Cuccittini", "Lionel Messi"),
    ("Ángel Fabián Di María Hernández", "Angel Di Maria"),
])
def test_short_names_can_omit_middle_names_without_source_aliases(name, query_name):
    player = MatchPlayer(900001, name, 779)
    step = dict(SHOT, player_id=player.player_id, shot_outcome="Goal")
    proposal = ready(team=None, steps=[step])
    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200, json=_chat_body(proposal))))
    question = f"Show me all of {query_name}’s goals in this match"
    result = interpret_question(question, TEAMS, client, players={player.player_id: player})
    assert result.status == "ready" and result.query.team_id == 779
    assert result.query.to_dict()["steps"] == [step]


def test_official_nacho_alias_does_not_match_nacho_monreal():
    question = "Show me all of Nacho’s goals in this match"
    step = dict(SHOT, player_id=NACHO.player_id, shot_outcome="Goal")

    def handler(request):
        context = json.loads(json.loads(request.content)["messages"][1]["content"])
        roster = {entry["player_id"]: entry for entry in context["players"]}
        assert "Nacho" in roster[NACHO.player_id]["aliases"]
        assert "Nacho Monreal" in roster[MONREAL.player_id]["aliases"]
        return httpx.Response(200, json=_chat_body(ready(team=None, steps=[step])))

    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(handler))
    players = {player.player_id: player for player in (MONREAL, NACHO)}
    result = interpret_question(question, PORTUGAL_SPAIN, client, players=players)
    assert result.status == "ready" and result.query.team_id == 772
    assert result.query.to_dict()["steps"] == [step]


@pytest.mark.parametrize(("player_id", "outcome", "team", "message"), [
    (None, "Goal", None, "player"),
    (5201, "Goal", None, "player"),
    (123, "Goal", None, "player"),
    (5207, None, None, "outcome"),
    (5207, "Goal", "Spain", "Choose Portugal or Spain"),
])
def test_ronaldo_query_rejects_dropped_or_conflicting_constraints(player_id, outcome, team, message):
    proposal = ready(team=team, steps=[dict(SHOT, player_id=player_id, shot_outcome=outcome)])
    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200, json=_chat_body(proposal))))
    players = {player.player_id: player for player in (RONALDO, RAMOS)}
    result = interpret_question(RONALDO_QUESTION, PORTUGAL_SPAIN, client, players=players)
    assert result.status == "clarify" and result.query is None and message in result.message


def test_short_player_name_matching_multiple_players_asks_for_clarification():
    other_ronaldo = MatchPlayer(123, "Ronaldo Silva", 780)
    proposal = ready(team=None, steps=[dict(SHOT, player_id=RONALDO.player_id, shot_outcome="Goal")])
    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200, json=_chat_body(proposal))))
    players = {player.player_id: player for player in (RONALDO, other_ronaldo)}
    result = interpret_question("Show me Ronaldo's goals.", PORTUGAL_SPAIN, client, players=players)
    assert result.status == "clarify" and result.query is None


@pytest.mark.parametrize("question", ["Show long shots by Portugal.", "Show shots on goal by Portugal."])
def test_ordinary_shot_wording_does_not_add_player_or_goal_filters(question):
    long = MatchPlayer(9876, "Shane Long", 772)
    synthetic = MatchPlayer(9877, "Portugal player 1", 780)
    proposal = ready(team="Portugal")
    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(lambda _: httpx.Response(200, json=_chat_body(proposal))))
    players = {player.player_id: player for player in (long, synthetic)}
    result = interpret_question(question, PORTUGAL_SPAIN, client, players=players)
    assert result.status == "ready" and result.query.to_dict()["steps"] == [SHOT]


@pytest.mark.parametrize("proposed_team", ["Spain", "ESP", "西班牙"])
def test_euro_final_chinese_question_grounds_spain_in_the_selected_match(proposed_team):
    question = "给我看看西班牙在 2024 年欧洲杯决赛里的所有射门。"
    teams = {772: "Spain", 768: "England"}

    def handler(request):
        body = json.loads(request.content)
        scope = json.loads(body["messages"][1]["content"])
        assert scope["question"] == question
        assert scope["teams"][0]["name"] == "Spain"
        assert "西班牙" in scope["teams"][0]["aliases"]
        return httpx.Response(200, json=_chat_body(ready(team=proposed_team)))

    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL,
                                   transport=httpx.MockTransport(handler))
    result = interpret_question(question, teams, client)
    assert result.status == "ready"
    assert result.query.to_dict() == {
        "team_id": 772, "steps": [SHOT], "max_duration_ms": None, "same_official_possession": True,
    }


@pytest.mark.parametrize(("status", "body", "message"), [
    (402, {"error": {"message": "private provider details"}}, "credit"),
    (200, {**_chat_body(ready()), "error": {"message": "private provider details"}}, "could not complete"),
    (200, _chat_body(ready(team="private provider details"), finish_reason="length"), "incomplete"),
])
def test_openrouter_rejects_failed_or_truncated_proposals_without_echo(status, body, message):
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    client = OpenRouterModelClient("offline-openrouter", DEFAULT_OPENROUTER_MODEL, transport=transport)
    with pytest.raises(InterpretationError, match=message) as error:
        interpret_question("Show shots by Argentina.", TEAMS, client)
    assert "private provider details" not in str(error.value)
