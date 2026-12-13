import pathlib
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'healer'))
from model import BOS, EOS, Model
from train import Adam, dialogue_batch, read_dialogues


class HealerModelTests(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(36)
        self.model = Model.random(self.rng, embedding=7, hidden=9)

    def test_one_step_matches_finite_difference_for_each_parameter_array(self):
        inputs = np.array([[BOS, BOS], [65, 66], [66, 65]])
        targets = np.array([[65, 66], [66, 65], [EOS, EOS]])
        _, gradients = self.model.loss(inputs, targets, backward=True)
        delta = np.float32(.002)
        for weights, gradient in zip(self.model.weights, gradients):
            index = np.unravel_index(np.abs(gradient).argmax(), gradient.shape)
            original = weights[index].copy()
            weights[index] = original + delta
            right = self.model.loss(inputs, targets)
            weights[index] = original - delta
            left = self.model.loss(inputs, targets)
            weights[index] = original
            self.assertAlmostEqual(float(gradient[index]), float((right - left) / (2 * delta)), delta=.002)

    def test_teacher_forcing_reduces_error_from_random_weights(self):
        inputs = np.array([[BOS], [65], [66]])
        targets = np.array([[65], [66], [EOS]])
        initial = self.model.loss(inputs, targets)
        opt = Adam(self.model.weights)
        for _ in range(45):
            _, gradients = self.model.loss(inputs, targets, backward=True)
            opt.update(self.model.weights, gradients, .02)
        self.assertLess(self.model.loss(inputs, targets), initial / 2)

    def test_portable_weights_round_trip_and_reject_truncated_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'model.hlr'
            self.model.save(path)
            loaded = Model.load(path)
            np.testing.assert_array_equal(loaded.first_logits('Hello')[1], self.model.first_logits('Hello')[1])
            path.write_bytes(path.read_bytes()[:-4])
            with self.assertRaisesRegex(ValueError, 'size'):
                Model.load(path)

    def test_supervised_mask_only_scores_answer_and_stop_token(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'pairs.jsonl'
            path.write_text('{"prompt":"Q","reply":"AB","source":"Test fixture"}\n')
            rows = read_dialogues(path, 30)
            _, targets, mask = dialogue_batch(rows, self.rng, 30, 1)
            self.assertEqual(targets[mask.astype(bool)].tolist(), [65, 66, EOS])
