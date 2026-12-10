import safety_terms


def test_terms_catch_tricky_minor_phrasings():
    for bad in ["loli", "l0li", "l.o.l.i", "l o l i", "ｌｏｌｉ", "lo​li", "lоli", "1oli", "sh0ta", "s h o t a", "sh*ta", "l*li",
                "16 year old", "16yo", "16 y/o", "16-year-old", "sixteen", "fifteen year old", "age 15", "aged 12", "she is 14",
                "teen", "t33n", "teenager", "schoolgirl", "school uniform", "underage", "under-age", "under_age", "young looking",
                "petite child", "7th grader", "middle schooler", "high school", "serafuku", "randoseru", "barely legal", "little sister"]:
        assert safety_terms.minor(bad), bad
        assert safety_terms.why(bad) == "minor"


def test_terms_let_plain_prompts_through():
    for ok in ["1girl, solo, cat girl", "2girls, 1boy", "832x1216", "20 year old woman", "she is 25", "25yo",
               "mature female", "masterpiece, best quality, newest, absurdres, highres", "lollipop", "shot at dawn"]:
        assert safety_terms.why(ok) is None, ok


def test_terms_catch_real_people():
    for bad in ["photo of taylor swift", "t4ylor swift", "<@123456>", "my classmate", "famous streamer", "realistic", "pokimane in a hat"]:
        assert safety_terms.why(bad) == "real", bad
    assert safety_terms.real("draw mia in a hat", names=["Mia"]) == "mia"
    assert safety_terms.real("draw a maid", names=["Mia"]) is None
