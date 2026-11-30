"""Write the synthetic invoice book used by every experiment to data/synthetic_book.csv.

    python -m experiments.generate_data

The book is fully determined by the seed in experiments/common.py, so the file
is byte-identical on every machine; its SHA-256 is printed and recorded in
results/environment.json by the experiment scripts.
"""

from anchordedup.data import book_from_csv, book_to_csv, generate_book

from .common import BOOK_CSV, DATA, SEEDS, sha256_file


def main() -> None:
    DATA.mkdir(exist_ok=True)
    book = generate_book(seed=SEEDS["book"])
    book_to_csv(book, BOOK_CSV)
    assert book_from_csv(BOOK_CSV) == book, "CSV round trip changed the data"
    print(f"wrote {len(book)} invoices to {BOOK_CSV} (sha256 {sha256_file(BOOK_CSV)})")


if __name__ == "__main__":
    main()
