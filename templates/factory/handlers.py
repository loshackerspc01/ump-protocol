"""Pure statistics over a validated input artifact."""


def statistics(payload, artifacts, attempt):
    text = artifacts["source"]["text"]
    words = text.split()
    letters = sum(map(len, words))
    return {"words": len(words), "characters": len(text),
            "mean_word_length_hundredths": (100 * letters + len(words) // 2) // len(words)}
