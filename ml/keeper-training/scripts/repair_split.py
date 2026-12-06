"""Drop contaminated or duplicate validation rows from a legacy NPZ, without changing training."""

import argparse
from pathlib import Path

import numpy as np

from src.dataset_split import clean_validation, flat_keys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with np.load(args.dataset) as data:
        flat, offsets = data["flat_ids"], data["offsets"]
        keys = flat_keys(flat, offsets)
        n_val = int(data["n_val"][0])
        val, train = clean_validation(keys, range(n_val), list(range(n_val, len(keys))))
        order = val + train
        seqs = [flat[offsets[i]:offsets[i + 1]] for i in order]
        with args.output.open("xb") as out:
            np.savez_compressed(out, flat_ids=np.concatenate(seqs),
                                offsets=np.r_[0, np.cumsum([len(seq) for seq in seqs], dtype=np.int64)],
                                targets=data["targets"][order], weights=data["weights"][order],
                                n_val=np.array([len(val)], dtype=np.int64))
    print(f"Validation: {n_val} -> {len(val)} unique, unseen inputs. Training unchanged: {len(train)}.")


if __name__ == "__main__":
    main()
