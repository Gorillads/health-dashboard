import logging

from healthdash.logging_setup import RedactingFilter, redact, register_secret


def test_redacts_message_args_and_exceptions(caplog):
    secret = "sk-test-1234567890"
    register_secret(secret)
    logger = logging.getLogger("t")
    logger.addFilter(RedactingFilter())
    with caplog.at_level(logging.INFO):
        logger.info("calling with key %s", secret)
        try:
            raise ValueError(f"bad header api-key={secret}")
        except ValueError:
            logger.exception("failed")
    text = caplog.text
    assert secret not in text
    assert "***" in text
    assert redact(f"x{secret}y") == "x***y"


def test_short_values_not_registered():
    register_secret("abc")
    assert redact("abc") == "abc"
