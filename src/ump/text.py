"""Trusted text normalization used by the demo and the reference Runtime."""


def normalize(data: dict) -> dict:
    return {"text": " ".join(data["text"].split())}
