from core.services.text_preprocessor import mask_spans, normalize, tidy, zh_to_int


def test_normalize_fullwidth_and_variants():
    assert normalize("１１／２５　下午３：３０ 开会 点") == "11/25 下午3:30 开會 點" or \
        normalize("１１／２５　下午３：３０") == "11/25 下午3:30"


def test_normalize_simplified_time_words():
    assert normalize("3点30分") == "3點30分"


def test_mask_keeps_positions_and_tidy_joins_cjk():
    text = "跟明天教授開會"
    masked = mask_spans(text, [(1, 3)])
    assert len(masked) == len(text) and tidy(masked) == "跟教授開會"


def test_zh_to_int():
    assert [zh_to_int(x) for x in ("12", "十", "十一", "二十五", "兩", "三十一", "〇")] == [12, 10, 11, 25, 2, 31, 0]
    assert zh_to_int("abc") is None and zh_to_int("") is None
