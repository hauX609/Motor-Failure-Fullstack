"""Pure unit tests for utils/validators.py -- no Flask app or DB needed."""

from utils.validators import Validator


class TestValidateEmail:
    def test_accepts_normal_address(self):
        assert Validator.validate_email("user@example.com") is True

    def test_rejects_missing_at_sign(self):
        assert Validator.validate_email("not-an-email") is False

    def test_rejects_empty_string(self):
        assert Validator.validate_email("") is False

    def test_rejects_overlong_address(self):
        assert Validator.validate_email("a" * 250 + "@example.com") is False


class TestValidateMotorId:
    def test_accepts_normal_id(self):
        assert Validator.validate_motor_id("Motor-A-01") is True

    def test_rejects_empty(self):
        assert Validator.validate_motor_id("") is False

    def test_rejects_overlong(self):
        assert Validator.validate_motor_id("M" * 51) is False

    def test_rejects_sql_injection_characters(self):
        for payload in ["Motor' OR '1'='1", 'Motor"; DROP TABLE motors;--', "Motor/*x*/"]:
            assert Validator.validate_motor_id(payload) is False


class TestValidateUsername:
    def test_accepts_valid_username(self):
        assert Validator.validate_username("smoke_user.01") is True

    def test_rejects_too_short(self):
        assert Validator.validate_username("ab") is False

    def test_rejects_invalid_characters(self):
        assert Validator.validate_username("bad user!") is False


class TestValidatePassword:
    def test_accepts_8_chars(self):
        assert Validator.validate_password("12345678") is True

    def test_rejects_7_chars(self):
        assert Validator.validate_password("1234567") is False

    def test_rejects_none(self):
        assert Validator.validate_password(None) is False


class TestValidateOtp:
    def test_accepts_6_digits(self):
        assert Validator.validate_otp("123456") is True

    def test_rejects_5_digits(self):
        assert Validator.validate_otp("12345") is False

    def test_rejects_non_digits(self):
        assert Validator.validate_otp("12a456") is False


class TestSeverityHelpers:
    def test_normalize_severity_canonicalizes_case(self):
        assert Validator.normalize_severity("critical") == "Critical"
        assert Validator.normalize_severity("WARNING") == "Warning"

    def test_normalize_severity_rejects_unknown(self):
        assert Validator.normalize_severity("urgent") == ""

    def test_validate_severity(self):
        assert Validator.validate_severity("degrading") is True
        assert Validator.validate_severity("urgent") is False

    def test_get_alert_severity_for_status_maps_optimal_to_warning(self):
        assert Validator.get_alert_severity_for_status("Optimal") == "Warning"

    def test_get_alert_severity_for_status_passes_through_critical(self):
        assert Validator.get_alert_severity_for_status("Critical") == "Critical"


class TestLimitsAndDays:
    def test_validate_limit_within_range(self):
        assert Validator.validate_limit(100) is True

    def test_validate_limit_rejects_over_max(self):
        assert Validator.validate_limit(5000, max_limit=1000) is False

    def test_validate_days_within_range(self):
        assert Validator.validate_days(30) is True

    def test_validate_days_rejects_zero(self):
        assert Validator.validate_days(0) is False
