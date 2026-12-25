from common.constants import ArtifactKind as K
from workflow.constraints import check_text


def test_an_instagram_caption_over_150_characters_fails() -> None:
    assert check_text(K.CAPTION_INSTAGRAM, "x" * 150) == []
    assert check_text(K.CAPTION_INSTAGRAM, "x" * 151) == ["151 characters; the limit is 150."]


def test_empty_text_fails_for_every_text_kind() -> None:
    for kind in (K.LETTER_TEXT, K.MESSAGE_WHATSAPP, K.POST_LINKEDIN):
        assert check_text(kind, "  \n") == ["The text is empty."]


def test_a_channel_with_no_stated_limit_is_not_given_an_invented_one() -> None:
    assert check_text(K.POST_LINKEDIN, "x" * 5000) == []
