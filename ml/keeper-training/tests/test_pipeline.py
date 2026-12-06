import unittest

import numpy as np
import torch

from scripts.ab_benchmark import alert_gates
from scripts.matched_benchmark import choose_threshold, conversation_metrics
from scripts.tune_priority_head import balanced_loss
from src.dataset_split import clean_validation, split_rows


class PipelineTests(unittest.TestCase):
    def test_priority_loss_does_not_dilute_rare_positives(self):
        logits = torch.tensor([[[0., 0., 1., 3.]], [[3., 1., 0., 0.]]])
        targets = torch.tensor([[[0., 0., 1., 0.]], [[1., 0., 0., 0.]]])
        order = [0, 1, 1, 1, 1]
        torch.testing.assert_close(balanced_loss(logits, targets), balanced_loss(logits[order], targets[order]))
        with self.assertRaisesRegex(ValueError, "active and inactive"):
            balanced_loss(logits[:1], targets[:1])

    def test_family_split_with_cross_family_token_collision(self):
        seqs = [[2, x] for x in [1, 2, 2, 3, 4, 4, 5, 6, 7]]
        groups = ["a", "a", "b", "b", None, None, None, None, None]
        for seed in range(8):
            val, train = split_rows(seqs, 3, seed, groups)
            val_tokens = {tuple(seqs[i]) for i in val}
            self.assertEqual(len(val), len(val_tokens))
            self.assertTrue(val_tokens.isdisjoint(tuple(seqs[i]) for i in train))
            self.assertTrue({groups[i] for i in val if groups[i]}.isdisjoint(groups[i] for i in train))

    def test_legacy_repair_preserves_training(self):
        self.assertEqual(clean_validation(["a", "b", "a", "c", "b"], [0, 1, 2], [3, 4]), ([0], [3, 4]))

    def test_threshold_ties_and_non_alertable_categories(self):
        probs = np.array([[.1, .1, .4, .4], [.34, .33, .33, 0]], dtype=np.float32)
        self.assertAlmostEqual(float(alert_gates(probs, "windows")[1].max()), .4)
        np.testing.assert_allclose(alert_gates(probs, "android")[1], [.9, -1])
        scores = [.5, .5, .75, -1]
        t = choose_threshold(scores, .5)
        self.assertEqual(sum(x >= t for x in scores), 1)

    def test_conversation_onset_misses_and_alert_burden(self):
        class Model:
            def predict(self, text, rule, threshold):
                return (None if text == "none" else {"category": text}), 0

        rows = [
            {"category": "none", "first_actionable_turn": None, "windows": ["scams", "scams"]},
            {"category": "scams", "first_actionable_turn": 2, "windows": ["scams", "none", "scams"]},
            {"category": "grooming", "first_actionable_turn": 1, "windows": ["scams"]},
        ]
        result = conversation_metrics(Model(), rows, "windows", .8)
        self.assertEqual(result["false_alert_conversations"], 1)
        self.assertEqual(result["any_alert_before_onset"], 1)
        self.assertEqual(result["any_alert_at_or_after_onset"], 2)
        self.assertEqual(result["missed_correct_category"], 1)
        self.assertEqual(result["median_turns_to_correct_alert_among_detected"], 1)
