import pytest

from core.services.event_title_parser import extract_title


@pytest.mark.parametrize("remaining,title", [
    ("跟教授開會", "跟教授開會"),
    ("  , meeting with the project team", "Meeting with the project team"),
    ("記得 交報告", "交報告"),
    ("主題:專案進度討論", "專案進度討論"),
    ("日期: 時間: 主題:專案會議", "專案會議"),
    ("Dinner for Mom's birthday", "Dinner for Mom's birthday"),
    ("Trip to Tokyo", "Trip to Tokyo"),
    ("請 開會", "開會"),
    ("on  team lunch", "Team lunch"),
])
def test_title_extraction(remaining, title):
    result = extract_title(remaining)
    assert result.title == title and result.reliable


def test_purpose_clause_moves_to_description():
    result = extract_title("Let's meet with WSP to discuss the ITS department planning.")
    assert result.title == "Meet with WSP"
    assert result.description == "Discuss the ITS department planning"


def test_extra_clauses_go_to_description():
    result = extract_title("跟客戶開會，討論新專案報價")
    assert result.title == "跟客戶開會" and result.description == "討論新專案報價"


def test_keywordless_text_is_a_guess():
    result = extract_title("看電影")
    assert result.title == "看電影" and not result.reliable


@pytest.mark.parametrize("remaining", ["", "   ", ",,, ", "the", "please", "謝謝", "a"])
def test_no_reliable_title_is_not_invented(remaining):
    assert extract_title(remaining).title == ""


def test_long_title_is_truncated_and_kept_in_description():
    result = extract_title("meeting " + "word " * 30)
    assert result.title.endswith("…") and len(result.title) <= 50
    assert result.description.lower().startswith("meeting")
