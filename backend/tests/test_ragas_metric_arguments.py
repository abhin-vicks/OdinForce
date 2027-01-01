from backend.evaluation.ragas_runner import _metric_arguments


def test_factual_correctness_receives_only_response_and_reference():
    kwargs = _metric_arguments(
        "factual_correctness",
        question="Who is Spider-Man?",
        answer="Spider-Man is Peter Parker.",
        contexts=["Spider-Man is Peter Parker."],
        reference="Peter Parker is Spider-Man.",
    )

    assert kwargs == {
        "response": "Spider-Man is Peter Parker.",
        "reference": "Peter Parker is Spider-Man.",
    }
