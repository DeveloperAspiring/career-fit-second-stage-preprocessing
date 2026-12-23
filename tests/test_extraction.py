import unittest
from secondary.extraction import parse
from secondary.contracts import Fault


class Extraction(unittest.TestCase):
    def test_references(self):
        result = parse("[1] 사업 추진 [605]\n[605] 생산 확대 [605]", {605}, 2)
        self.assertEqual([r["source"] for r in result], [605,605])
        self.assertEqual(parse("없음", {605}, 2), [])

    def test_ambiguous(self):
        for answer in ("[1] 개발 [605]", "[1] 개발 [2]", "[605] 개발 [2] [605]",
                       "[8] 다른 그룹", "없음\n[605] 개발", "[605] 없음", "",
                       "[605] 사업\n[605] 연구\n[605] 개발"):
            with self.subTest(answer=answer), self.assertRaises(Fault):
                parse(answer, {1,605}, 2)
