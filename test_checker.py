import os
import unittest

from checker import check, SUPPORTED, PARTIAL, UNSUPPORTED, CONTRADICTED, OFF_TOPIC, SKIPPED

HERE = os.path.dirname(__file__)


def read(name):
    with open(os.path.join(HERE, "examples", name), encoding="utf-8") as f:
        return f.read()


POLICY = read("policy.txt")


def verdicts(answer):
    return [c.verdict for c in check(POLICY, answer).claims]


class CoreCases(unittest.TestCase):
    def test_supported(self):
        r = check(POLICY, read("supported.txt"))
        self.assertEqual([c.verdict for c in r.claims], [SUPPORTED, SUPPORTED])
        self.assertTrue(r.ok)

    def test_unsupported(self):
        r = check(POLICY, read("unsupported.txt"))
        self.assertEqual([c.verdict for c in r.claims], [UNSUPPORTED, UNSUPPORTED])
        self.assertFalse(r.ok)

    def test_in_between(self):
        # two true claims + one invented ("confirmation email")
        r = check(POLICY, read("mixed.txt"))
        self.assertEqual([c.verdict for c in r.claims], [SUPPORTED, UNSUPPORTED, SUPPORTED])
        self.assertFalse(r.ok)
        invented = r.claims[1]
        self.assertIn("confirmation", invented.missing_terms)


class Stretches(unittest.TestCase):
    def test_contradiction_number_and_negation(self):
        r = check(POLICY, read("contradicts.txt"))
        self.assertEqual([c.verdict for c in r.claims], [CONTRADICTED, CONTRADICTED])
        self.assertIn("60", r.claims[0].reason)

    def test_off_topic_whole_answer(self):
        self.assertEqual(verdicts(read("offtopic.txt")), [OFF_TOPIC])

    def test_partial_when_answer_adds_detail(self):
        self.assertEqual(
            verdicts("Refunds are issued to the original payment method, usually by bank transfer."),
            [PARTIAL])

    def test_new_number_is_not_silently_supported(self):
        # reference says nothing about 10 days for final sale items
        self.assertNotEqual(verdicts("Final sale items cannot be returned after 10 days."), [SUPPORTED])

    def test_chitchat_is_skipped(self):
        self.assertEqual(verdicts("Hope this helps!"), [SKIPPED])

    def test_omitted_requirement_is_flagged(self):
        r = check(POLICY, "You can return unused items within 30 days of delivery for a full refund.")
        self.assertTrue(any("final sale" in o for o in r.omitted))


if __name__ == "__main__":
    unittest.main()
