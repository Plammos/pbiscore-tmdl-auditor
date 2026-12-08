from app.core.api_keys import generate_api_key, hash_api_key, verify_api_key


class TestApiKeyGeneration:
    def test_generate_key_format(self):
        """Generated key starts with sk_live_ and is 44 chars total."""
        raw_key, prefix = generate_api_key()
        assert raw_key.startswith("sk_live_")
        assert len(raw_key) == 44  # "sk_live_" (8) + 36 chars
        assert prefix == raw_key[:12]

    def test_generate_unique_keys(self):
        """Each call produces a unique key."""
        keys = {generate_api_key()[0] for _ in range(10)}
        assert len(keys) == 10

    def test_hash_and_verify(self):
        """hash_api_key produces a hash that verify_api_key can validate."""
        raw_key, _ = generate_api_key()
        hashed = hash_api_key(raw_key)
        assert hashed != raw_key
        assert verify_api_key(raw_key, hashed) is True

    def test_verify_wrong_key(self):
        """verify_api_key rejects incorrect keys."""
        raw_key, _ = generate_api_key()
        hashed = hash_api_key(raw_key)
        assert verify_api_key("sk_live_wrong_key_here_12345678901234", hashed) is False

    def test_hash_is_not_reversible(self):
        """Hash should not contain the original key."""
        raw_key, _ = generate_api_key()
        hashed = hash_api_key(raw_key)
        assert raw_key not in hashed
