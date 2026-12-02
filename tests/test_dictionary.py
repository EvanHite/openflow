from openflow.dictionary import Dictionary, guess_variants


def test_guesses_spoken_forms():
    assert "go high level" in {v.lower() for v in guess_variants("GoHighLevel")}
    assert "X Y Z Media" in guess_variants("XYZ Media")


def test_applies_terms_across_punctuation():
    d = Dictionary.parse("GoHighLevel\nXYZ Media\nKubernetes = cooper netties\n")
    text = "set it up in go high level, then Go, high-level again for x y z media on cooper netties"
    assert d.apply(text) == "set it up in GoHighLevel, then GoHighLevel again for XYZ Media on Kubernetes"


def test_whole_words_only():
    d = Dictionary.parse("Ace\n")
    assert d.apply("the race was ace") == "the race was Ace"


def test_comments_and_blank_lines():
    d = Dictionary.parse("# comment\n\n  OpenFlow  # inline\n")
    assert d.terms == ["OpenFlow"]
