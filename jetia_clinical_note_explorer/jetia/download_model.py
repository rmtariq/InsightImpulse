"""Download the local embedding model once. No clinical text is sent."""

from jetia.config import load_config
from jetia.embeddings import LocalSentenceEncoder


def main() -> None:
    config = load_config()
    encoder = LocalSentenceEncoder(config.embedding_model)
    encoder.load()
    vector = encoder.encode(["demam dan batuk", "tiada sesak nafas"])
    print(f"Model siap: {encoder.name}")
    print(f"Semakan: {encoder.revision}")
    print(f"Bentuk vektor: {tuple(vector.shape)}")


if __name__ == "__main__":
    main()
