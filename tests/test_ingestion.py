import unittest
from synthetic import fixture
from secondary.contracts import Fault
from secondary.ingestion import ingest


class Ingestion(unittest.TestCase):
    def test_scope(self):
        a, files = fixture(scope=[0, 2])
        self.assertEqual(list(ingest(a, files.__getitem__)[1]), [605, 901])

    def test_reject(self):
        for opts in (dict(input_stage="SECONDARY"), dict(corp_code="00000001"),
                     dict(input_result_id="500"), dict(input_validity_version="2"),
                     dict(scope=[1, 1]), dict(ids=[605, 605]),
                     dict(change=lambda r: r[1].update(locator={})),
                     dict(change=lambda r: r[0].update(text="교체")),
                     dict(change=lambda r: r[0].update(version_id="102"))):
            a, files = fixture(**opts)
            with self.subTest(opts=opts), self.assertRaises(Fault):
                ingest(a, files.__getitem__)

    def test_change(self):
        a, files = fixture()
        for name in files:
            with self.assertRaises(Fault):
                ingest(a, (files | {name: files[name].replace(b"GEMMA", b"SOL")+b" "}).__getitem__)
