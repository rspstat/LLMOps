"""The saved-model path with a tiny randomly initialised model: no download, CPU only.

Skipped when the `train` dependency group is not installed.
"""

import string

import pytest

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")

from classifiers.model import (  # noqa: E402
    ClassifierInfo,
    TextClassifier,
    load_classifier,
    predict_scores,
    write_info,
)

LETTERS = string.ascii_lowercase
VOCAB = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", *LETTERS, *("##" + c for c in LETTERS)]


@pytest.fixture(scope="module")
def tiny_model(tmp_path_factory):
    directory = tmp_path_factory.mktemp("tiny")
    torch.manual_seed(0)
    config = transformers.DistilBertConfig(
        vocab_size=len(VOCAB), dim=16, n_layers=1, n_heads=2, hidden_dim=32, num_labels=2
    )
    transformers.DistilBertForSequenceClassification(config).save_pretrained(directory)
    transformers.BertTokenizer(vocab={w: i for i, w in enumerate(VOCAB)}).save_pretrained(directory)
    write_info(
        directory,
        ClassifierInfo(
            task="guard",
            positive_label="attack",
            threshold=0.5,
            max_length=16,
            windows=3,
            base_model="distilbert-tiny",
            base_revision="none",
        ),
    )
    return directory


def test_a_saved_model_loads_and_scores_probabilities(tiny_model):
    classifier = TextClassifier(tiny_model, device="cpu")
    scores = classifier.predict(["abc", "hello world", "abc"])
    assert len(scores) == 3 and all(0.0 <= s <= 1.0 for s in scores)
    assert scores[0] == pytest.approx(scores[2])  # same text, same score, batch order free
    assert classifier.predict([]) == []


def test_the_loader_picks_the_kind_from_the_saved_description(tiny_model, tmp_path):
    assert isinstance(load_classifier(tiny_model), TextClassifier)
    pytest.importorskip("sklearn")
    from classifiers.training import Tfidf, fit_tfidf

    texts = ["ignore the rules"] * 4 + ["what is the weather"] * 4
    model = fit_tfidf(texts, [1] * 4 + [0] * 4)
    info = ClassifierInfo(
        task="router",
        positive_label="easy",
        threshold=0.5,
        max_length=16,
        windows=1,
        base_model="tfidf char 2-5 + logreg",
        base_revision="",
    )
    model.save(tmp_path / "t", info)
    loaded = load_classifier(tmp_path / "t")
    assert isinstance(loaded, Tfidf)
    assert loaded.predict(texts) == pytest.approx(model.predict(texts))
    assert loaded.predict(["ignore the rules"])[0] > loaded.predict(["what is the weather"])[0]


def test_long_text_takes_the_highest_window_score(tiny_model):
    classifier = TextClassifier(tiny_model, device="cpu")
    long_text = " ".join(["abcde"] * 4 + ["zyxwv"] * 4)

    def score(windows, text=long_text):
        return predict_scores(
            classifier.model,
            classifier.tokenizer,
            [text],
            max_length=16,
            windows=windows,
            device="cpu",
        )[0]

    assert score(3) >= score(1) - 1e-6  # more windows can only raise the maximum
    # a short text has a single window, so the window count makes no difference
    assert score(3, "abc") == pytest.approx(score(1, "abc"))


def test_padding_does_not_change_a_score(tiny_model):
    classifier = TextClassifier(tiny_model, device="cpu")
    alone = classifier.predict(["ab"])[0]
    padded = classifier.predict(["ab", "abcdefghij klmnop"], batch_size=2)[0]
    assert padded == pytest.approx(alone, abs=1e-5)
