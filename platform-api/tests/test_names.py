from platform_api.builder.names import NAME_LIMIT, free_name


def test_a_free_name_stays_as_it_is():
    assert free_name(" Weekly digest ", ["Software watchlist"]) == "Weekly digest"


def test_a_taken_name_gets_the_next_free_number_whatever_its_case():
    taken = ["Weekly digest", "weekly DIGEST 2"]
    assert free_name("Weekly Digest", taken) == "Weekly Digest 3"


def test_a_taken_numbered_name_counts_on_from_its_number():
    assert free_name("Weekly digest 2", ["Weekly digest 2"]) == "Weekly digest 3"


def test_a_long_taken_name_is_cut_to_fit_its_number():
    long = "x" * NAME_LIMIT
    named = free_name(long, [long])
    assert named == f"{'x' * (NAME_LIMIT - 2)} 2" and len(named) == NAME_LIMIT
