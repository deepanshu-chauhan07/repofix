from shop.customers import normalize_email


def test_email_is_trimmed():
    assert normalize_email(" Asha@Example.com") == "asha@example.com"
    assert normalize_email("asha@example.com\n") == "asha@example.com"
