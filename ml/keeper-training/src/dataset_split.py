"""Validation rows lead the NPZ; repeated examples may weight training, not validation."""

from collections import defaultdict
import random

import numpy as np


def clean_validation(keys, validation, training):
    seen = {keys[i] for i in training}
    kept = []
    for i in validation:
        if keys[i] not in seen:
            kept.append(i)
            seen.add(keys[i])
    if not kept or not training:
        raise ValueError("No independent validation or training examples remain")
    return kept, training


def split_rows(sequences, target_size, seed, groups=None):
    keys = [np.asarray(seq, dtype=np.int32).tobytes() for seq in sequences]
    buckets = defaultdict(list)
    for i, key in enumerate(keys):
        group = groups[i] if groups is not None else None
        buckets[key if group is None else group].append(i)
    families = list(buckets.values())
    random.Random(seed).shuffle(families)
    validation, training = [], []
    unique = set()
    for family in families:
        if len(unique) < target_size:
            validation.extend(family)
            unique.update(keys[i] for i in family)
        else:
            training.extend(family)
    return clean_validation(keys, validation, training)


def flat_keys(flat_ids, offsets):
    return [flat_ids[a:b].tobytes() for a, b in zip(offsets, offsets[1:])]
