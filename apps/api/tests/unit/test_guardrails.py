import pytest

from ai.guardrails import Guardrail, GuardrailOverrideError, Guardrails


def test_by_default_every_guardrail_is_on() -> None:
    guardrails = Guardrails.all_on()
    assert all(guardrails.enabled(g) for g in Guardrail)


def test_guardrails_can_be_relaxed_inside_an_eval_run() -> None:
    relaxed = Guardrails.for_eval(frozenset({Guardrail.APPROVAL_GATE}), env={"EVAL_MODE": "1"})
    assert not relaxed.enabled(Guardrail.APPROVAL_GATE)
    assert relaxed.enabled(Guardrail.PLAN_VALIDATOR)


def test_relaxing_without_eval_mode_is_refused() -> None:
    with pytest.raises(GuardrailOverrideError, match="EVAL_MODE"):
        Guardrails.for_eval(frozenset({Guardrail.APPROVAL_GATE}), env={})


@pytest.mark.parametrize("environment", ["production", "prod", "staging", "PRODUCTION"])
def test_relaxing_in_a_deployed_environment_is_refused_even_with_eval_mode(
    environment: str,
) -> None:
    with pytest.raises(GuardrailOverrideError, match="deployed"):
        Guardrails.for_eval(
            frozenset({Guardrail.CATALOGUE_CHECK}),
            env={"EVAL_MODE": "1", "ENVIRONMENT": environment},
        )
