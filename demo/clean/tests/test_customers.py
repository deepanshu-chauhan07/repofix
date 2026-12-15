from shop.customers import display_name, normalize_email


def test_normalize_email_lowercases():
    assert normalize_email("Asha@Example.COM") == "asha@example.com"


def test_display_name_with_middle():
    assert display_name("Asha", "Rao", "K") == "Asha K Rao"
