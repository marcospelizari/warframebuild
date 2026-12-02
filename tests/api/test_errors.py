import pickle

from app.api.errors import ApiFailure


def test_api_failure_survives_a_process_boundary() -> None:
    """Deep review 01 R10: pickled whole, status, error and Retry-After included."""
    failure = ApiFailure(429, "rate_limited", "slow down", None, retry_after=3)
    back = pickle.loads(pickle.dumps(failure))
    assert (back.status, back.error, back.headers) == (429, failure.error, {"Retry-After": "3"})
    assert str(back) == "slow down"
