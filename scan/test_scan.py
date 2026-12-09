"""Unit tests for the scanner. Run with: python -m unittest discover scan"""
import argparse
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import changekeep_scan as scanner  # noqa: E402
import detect  # noqa: E402

EMAILS = [f"person{i}@example.com" for i in range(20)]
NOTE = "The customer called about a delivery and asked to be contacted again next week by phone."


def arguments(**changes):
    base = dict(type="postgres", name="crm", ai="off", model=None, local_url=None, send_samples=False, sample=200)
    base.update(changes)
    return argparse.Namespace(**base)


def columns(table, rows):
    return {table: scanner.from_documents(table, rows)}


class Patterns(unittest.TestCase):
    def test_luhn(self):
        self.assertTrue(detect.is_card("4111 1111 1111 1111"))
        self.assertFalse(detect.is_card("4111 1111 1111 1112"))
        self.assertFalse(detect.is_card("1234"))

    def test_rut(self):
        self.assertTrue(detect.is_rut("12.345.678-5"))
        self.assertTrue(detect.is_rut("123456785"))
        self.assertFalse(detect.is_rut("12.345.678-9"))

    def test_cpf(self):
        self.assertTrue(detect.is_cpf("529.982.247-25"))
        self.assertFalse(detect.is_cpf("529.982.247-26"))
        self.assertFalse(detect.is_cpf("111.111.111-11"))

    def test_phone(self):
        self.assertTrue(detect.is_phone("+56 9 1234 5678"))
        self.assertFalse(detect.is_phone("12345"))

    def test_shape_hides_content(self):
        self.assertEqual(detect.shape("Ana Diaz"), "Aaa Aaaa")
        self.assertEqual(detect.shape("+56 9 1234"), "+99 9 9999")

    def test_name_hints(self):
        self.assertEqual(detect.name_hint("fullName"), "name")
        self.assertEqual(detect.name_hint("correo_electronico"), "email")
        self.assertEqual(detect.name_hint("contact.telefono"), "phone")
        self.assertEqual(detect.name_hint("fecha_nacimiento"), "birth_date")
        self.assertIsNone(detect.name_hint("product_name"))
        self.assertIsNone(detect.name_hint("amount"))


class Detection(unittest.TestCase):
    def test_values_decide_even_with_a_neutral_name(self):
        self.assertEqual(detect.detect("c7", EMAILS)[:2], ("email", "high"))

    def test_name_alone_is_medium(self):
        self.assertEqual(detect.detect("email", [])[:2], ("email", "medium"))

    def test_numbers_are_not_phones_without_a_hint(self):
        values = [str(10000000 + i) for i in range(18)] + ["abc", "def"]
        self.assertIsNone(detect.detect("reference", values))

    def test_long_text(self):
        self.assertEqual(detect.detect("c9", [NOTE] * 5)[:2], ("free_text", "medium"))

    def test_evidence_never_quotes_a_value(self):
        evidence = detect.detect("c7", EMAILS)[2]
        self.assertNotIn("@", evidence)


class Actions(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(detect.action_for("email", "postgres", True, False), ("tokenize", None))
        self.assertEqual(detect.action_for("phone", "mysql", True, False)[0], "mask")
        self.assertEqual(detect.action_for("health", "postgres", True, False)[0], "drop")
        self.assertEqual(detect.action_for("email", "mongodb", True, False), ("tokenize", None))
        self.assertEqual(detect.action_for("phone", "postgres", False, False)[0], "drop")
        self.assertIsNone(detect.action_for("email", "postgres", True, True)[0])
        self.assertEqual(detect.action_for("none", "postgres", True, False), (None, None))


class Documents(unittest.TestCase):
    def test_flatten(self):
        document = {"a": 1, "b": {"c": "x"}, "d": [{"e": 1}, {"e": 2}], "f": ["p", "q"]}
        self.assertEqual(sorted(scanner.flatten(document)), [("a", 1), ("b.c", "x"), ("d.e", 1), ("d.e", 2), ("f", "p"), ("f", "q")])

    def test_missing_fields_count_as_empty(self):
        found = scanner.from_documents("app.users", [{"_id": 1, "email": "a@example.com"}, {"_id": 2}])
        email = next(c for c in found if c.name == "email")
        self.assertEqual((len(email.values), email.seen), (1, 2))
        self.assertTrue(next(c for c in found if c.name == "_id").is_key)

    def test_description_without_samples_has_no_values(self):
        column = scanner.from_documents("t.t", [{"email": e} for e in EMAILS])[0]
        text = json.dumps(column.describe(False))
        self.assertNotIn("example.com", text)
        self.assertNotIn("person", text)
        self.assertIn("example.com", json.dumps(column.describe(True)))


class Scan(unittest.TestCase):
    ROWS = [{"id": i, "c7": EMAILS[i], "full_name": f"Person {i}", "amount": i * 10, "extra": "abc"} for i in range(20)]

    def test_rules_only(self):
        findings = {f["field"]: f for f in scanner.scan(arguments(), columns("public.customers", self.ROWS))}
        self.assertEqual(set(findings), {"c7", "full_name"})
        self.assertEqual(findings["c7"]["action"], "tokenize")
        self.assertEqual(findings["full_name"]["action"], "mask")

    def with_model(self, answer, **changes):
        seen = {}

        def fake(args, pending):
            seen["asked"] = {c.name for c in pending}
            return answer

        original, scanner.classify_with_ai = scanner.classify_with_ai, fake
        try:
            found = scanner.scan(arguments(ai="local", **changes), columns("public.customers", self.ROWS))
        finally:
            scanner.classify_with_ai = original
        return {f["field"]: f for f in found}, seen["asked"]

    def test_model_adds_findings(self):
        findings, asked = self.with_model({("public.customers", "extra"): ("health", "high", "medical terms")})
        self.assertEqual(findings["extra"]["action"], "drop")
        self.assertNotIn("c7", asked)

    def test_model_cannot_remove_a_finding(self):
        answer = {("public.customers", "full_name"): ("none", "high", "not personal"),
                  ("public.customers", "c7"): ("none", "high", "not personal")}
        findings, _ = self.with_model(answer)
        self.assertEqual(findings["full_name"]["category"], "name")
        self.assertEqual(findings["c7"]["category"], "email")

    def test_low_confidence_stays_out_of_the_proposal(self):
        findings, _ = self.with_model({("public.customers", "extra"): ("health", "low", "unclear")})
        text = scanner.proposal("crm", "postgres", list(findings.values()))
        self.assertNotIn("extra", text)
        self.assertIn("c7: tokenize", text)
        self.assertIn("low confidence", scanner.report(arguments(ai="local"), columns("public.customers", self.ROWS), list(findings.values())))

    def test_answers_about_unknown_columns_are_ignored(self):
        class Fake:
            @staticmethod
            def classify(prompt, batch, schema, model, url):
                return {"columns": [{"table": "public.customers", "column": "invented", "category": "email", "confidence": "high", "reason": "x"},
                                    {"table": "public.customers", "column": "extra", "category": "magic", "confidence": "high", "reason": "x"},
                                    {"table": "public.customers", "column": "amount", "category": "health", "confidence": "high", "reason": "x"}]}

        sys.modules["ai_local"], previous = Fake, sys.modules.get("ai_local")
        try:
            pending = [c for c in scanner.from_documents("public.customers", self.ROWS)]
            answers = scanner.classify_with_ai(arguments(ai="local"), pending)
        finally:
            if previous:
                sys.modules["ai_local"] = previous
            else:
                del sys.modules["ai_local"]
        self.assertEqual(set(answers), {("public.customers", "amount")})

    def test_a_reason_that_repeats_a_value_is_withheld(self):
        column = scanner.from_documents("t.t", [{"full_name": "Ana Rojas"}])[0]
        self.assertIn("withheld", scanner.safe_reason("names like Ana Rojas.", column))
        self.assertEqual(scanner.safe_reason("names of people.", column), "names of people")

    def test_report_never_quotes_values(self):
        tables = columns("public.customers", self.ROWS)
        text = scanner.report(arguments(), tables, scanner.scan(arguments(), tables))
        self.assertNotIn("example.com", text)
        self.assertNotIn("Person 3", text)

    def test_end_to_end_from_json(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "in.json")
            with open(source, "w") as handle:
                json.dump({"public.customers": self.ROWS}, handle)
            out, rep = os.path.join(folder, "p.yaml"), os.path.join(folder, "r.md")
            scanner.main(["--type", "postgres", "--name", "crm", "--from-json", source, "--output", out, "--report", rep])
            self.assertEqual(pathlib.Path(out).read_text(), "sources:\n  - name: crm\n    type: postgres\n    pii:\n      public.customers:\n"
                                               "        c7: tokenize\n        full_name: mask\n")
            self.assertIn("| public.customers | c7 | email | high | tokenize |", pathlib.Path(rep).read_text())


if __name__ == "__main__":
    unittest.main()
