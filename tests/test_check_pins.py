import unittest

import check_pins

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


class Pins(unittest.TestCase):
    def test_pinned_local_docker(self):
        text = (
            "steps:\n"
            "  - uses: actions/checkout@%s # v7.0.1\n"
            "    uses: github/codeql-action/upload-sarif@%s # v4\n"
            "jobs:\n  a:\n    uses: ./.github/workflows/dco.yml\n"
            "  - uses: docker://alpine@sha256:%s\n" % (SHA, SHA, "b" * 64))
        self.assertEqual(check_pins.problems("w.yml", text), [])

    def test_unpinned(self):
        text = ("  - uses: actions/checkout@v7\n"
                "  - uses: 'actions/setup-go@main'\n"
                "  - uses: actions/checkout@%s\n"
                "  - uses: docker://alpine:3\n" % SHA)
        found = check_pins.problems("w.yml", text)
        self.assertEqual(len(found), 4)
        self.assertIn("w.yml:1:", found[0])
        self.assertIn("no `# vX.Y.Z` comment", found[2])

    def test_short_hash(self):
        self.assertEqual(len(check_pins.problems("w.yml", "- uses: a/b@3d3c42e # v1\n")), 1)
