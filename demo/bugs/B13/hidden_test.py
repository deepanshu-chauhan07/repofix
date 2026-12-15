from shop.customers import display_name


def test_no_middle_name():
    assert display_name("Asha", "Rao") == "Asha Rao"


def test_empty_middle_name():
    assert display_name("Asha", "Rao", "") == "Asha Rao"
