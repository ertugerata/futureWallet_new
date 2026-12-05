"""PocketBase Filter Injection Protection Tests (Prompt 1)."""

from services.pb import ensure_user_filter, pb_compare, pb_eq, pb_escape, pb_filter


class TestPbEscape:
    """Tests for pb_escape function."""

    def test_escape_single_quote(self):
        """Single quote should be escaped."""
        result = pb_escape("O'Reilly")
        assert result == "O\\'Reilly"

    def test_escape_backslash(self):
        """Backslash should be escaped."""
        result = pb_escape(r"path\to\file")
        assert result == r"path\\to\\file"

    def test_escape_both(self):
        """Both quote and backslash should be escaped."""
        result = pb_escape(r"O'Reilly\path")
        assert result == "O\\'Reilly\\\\path"

    def test_none_raises(self):
        """None should raise ValueError."""
        try:
            pb_escape(None)
            raise AssertionError("Should have raised ValueError")
        except ValueError as e:
            assert "cannot be None" in str(e)

    def test_control_char_raises(self):
        """Control characters should raise ValueError."""
        try:
            pb_escape("test\x00value")
            raise AssertionError("Should have raised ValueError")
        except ValueError as e:
            assert "control characters" in str(e)


class TestPbEq:
    """Tests for pb_eq function."""

    def test_string_equality(self):
        """String equality filter."""
        result = pb_eq("name", "John")
        assert result == "name = 'John'"

    def test_string_with_quote(self):
        """String with quote should be escaped."""
        result = pb_eq("name", "O'Reilly")
        assert result == "name = 'O\\'Reilly'"

    def test_boolean_false(self):
        """Boolean false should not be quoted."""
        result = pb_eq("voided", False)
        assert result == "voided = false"

    def test_boolean_true(self):
        """Boolean true should not be quoted."""
        result = pb_eq("active", True)
        assert result == "active = true"

    def test_number(self):
        """Number should not be quoted."""
        result = pb_eq("age", 42)
        assert result == "age = 42"

    def test_float(self):
        """Float should not be quoted."""
        result = pb_eq("price", 3.14)
        assert result == "price = 3.14"

    def test_none(self):
        """None should become null."""
        result = pb_eq("deleted", None)
        assert result == "deleted = null"

    def test_invalid_field_name(self):
        """Invalid field name should raise ValueError."""
        try:
            pb_eq("invalid-field", "value")
            raise AssertionError("Should have raised ValueError")
        except ValueError as e:
            assert "Invalid field name" in str(e)


class TestPbCompare:
    """Tests for pb_compare function."""

    def test_less_than_or_equal(self):
        """Less than or equal comparison."""
        result = pb_compare("timestamp", "<=", "2024-01-01")
        assert result == "timestamp <= '2024-01-01'"

    def test_greater_than(self):
        """Greater than comparison."""
        result = pb_compare("amount", ">", 100)
        assert result == "amount > 100"

    def test_not_equal(self):
        """Not equal comparison."""
        result = pb_compare("status", "!=", "deleted")
        assert result == "status != 'deleted'"

    def test_contains(self):
        """Contains (~) comparison."""
        result = pb_compare("date", "~", "2024-01")
        assert result == "date ~ '2024-01'"

    def test_invalid_operator(self):
        """Invalid operator should raise ValueError."""
        try:
            pb_compare("field", "IN", "value")
            raise AssertionError("Should have raised ValueError")
        except ValueError as e:
            assert "Invalid operator" in str(e)

    def test_boolean_value(self):
        """Boolean value in comparison."""
        result = pb_compare("voided", "=", False)
        assert result == "voided = false"


class TestPbFilter:
    """Tests for pb_filter function."""

    def test_multiple_conditions(self):
        """Multiple conditions joined with &&."""
        result = pb_filter(["a = 1", "b = 2"])
        assert result == "a = 1 && b = 2"

    def test_single_condition(self):
        """Single condition."""
        result = pb_filter(["a = 1"])
        assert result == "a = 1"

    def test_empty_raises(self):
        """Empty conditions should raise ValueError."""
        try:
            pb_filter([])
            raise AssertionError("Should have raised ValueError")
        except ValueError as e:
            assert "cannot be empty" in str(e)


class TestEnsureUserFilter:
    """Tests for ensure_user_filter function."""

    def test_adds_user_filter(self):
        """Should add user filter when missing."""
        result = ensure_user_filter("asset_symbol = 'BTC'", "user123")
        assert "user = 'user123'" in result
        assert "asset_symbol = 'BTC'" in result

    def test_preserves_existing_user_filter(self):
        """Should preserve existing user filter if it matches."""
        filter_str = "user = 'user123' && asset_symbol = 'BTC'"
        result = ensure_user_filter(filter_str, "user123")
        assert result == filter_str

    def test_mismatched_user_raises(self):
        """Mismatched user filter should raise ValueError."""
        filter_str = "user = 'other_user' && asset_symbol = 'BTC'"
        try:
            ensure_user_filter(filter_str, "user123")
            raise AssertionError("Should have raised ValueError")
        except ValueError as e:
            assert "user mismatch" in str(e)

    def test_injection_attempt_blocked(self):
        """Filter injection attempt should be safely escaped."""
        # Attacker tries: user=' OR id != '
        malicious = "BTC' || id != '"
        result = ensure_user_filter(pb_eq("asset_symbol", malicious), "user123")
        # The malicious input should be escaped, not executed
        assert "user = 'user123'" in result
        assert "BTC\\' || id != \\'" in result
        # The malicious input should be a literal string value, not executable filter syntax
        # Verify the filter parses as: user = 'user123' AND asset_symbol = 'BTC\' || id != \''
        # The || and != inside the quotes are literal characters, not operators
        assert result.count("asset_symbol = '") == 1


class TestFilterInjectionProtection:
    """Integration tests for filter injection protection."""

    def test_sql_like_injection_blocked(self):
        """SQL-like injection should be neutralized."""
        malicious = "BTC' || '1'='1"
        safe_filter = pb_eq("asset_symbol", malicious)
        # The quote should be escaped
        assert "\\'" in safe_filter
        # The resulting filter should be safe
        assert "asset_symbol = 'BTC\\' || \\'1\\'=\\'1'" == safe_filter
        # The || and = inside the quotes are literal characters, not operators
        assert safe_filter.count("asset_symbol = '") == 1

    def test_backslash_injection_blocked(self):
        """Backslash injection should be neutralized."""
        malicious = r"test\'; DROP TABLE users;--"
        safe_filter = pb_eq("name", malicious)
        # Backslashes should be escaped
        assert "\\\\" in safe_filter
        # The backslash is escaped, so the quote is literal, not terminating the string
        assert safe_filter.count("name = '") == 1

    def test_full_query_injection_scenario(self):
        """Full query injection scenario."""
        # Simulate: filter = f"user='{user_id}' && asset='{asset}'"
        # Attacker provides asset = "BTC' || user != '"
        user_id = "user123"
        malicious_asset = "BTC' || user != '"
        filter_str = ensure_user_filter(pb_eq("asset_symbol", malicious_asset), user_id)

        # Should have correct user filter
        assert "user = 'user123'" in filter_str
        # Malicious part should be escaped
        assert "BTC\\' || user != \\'" in filter_str
        # Should NOT allow filter bypass - the malicious input is a literal string value
        assert filter_str.count("asset_symbol = '") == 1


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
