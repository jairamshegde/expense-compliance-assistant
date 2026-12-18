import pytest
from fastapi import HTTPException

from expense_compliance.limits.cap import check_message, count_tokens

AT_CAP = " a" * 200
OVER_CAP = " a" * 201


def test_message_cap_is_200_tokens() -> None:
    assert count_tokens(AT_CAP) == 200
    assert count_tokens(OVER_CAP) == 201

    check_message(AT_CAP)
    check_message(None)
    with pytest.raises(HTTPException) as refused:
        check_message(OVER_CAP)

    assert refused.value.status_code == 422
    assert refused.value.detail == "Keep your message under 200 tokens."
