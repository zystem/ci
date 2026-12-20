import unittest

import actionlint

TYPE = "{check_run_id: number; container: {id: string; network: string}; status: string}"


def report(message, kind="expression"):
    return {"message": message, "kind": kind, "filepath": "w.yml", "line": 1, "column": 1}


class Split(unittest.TestCase):
    def test_drops_only_the_new_job_properties(self):
        noise = [report('property "workflow_%s" is not defined in object type %s' % (p, TYPE))
                 for p in ("repository", "sha", "ref", "file_path")]
        real = [
            report('property "workflow_shaa" is not defined in object type %s' % TYPE),
            report('property "workflow_sha" is not defined in object type {foo: string}'),
            report('property "workflow_sha" is not defined in object type %s' % TYPE, kind="syntax-check"),
            report('context "runner" is not allowed here'),
        ]
        kept, dropped = actionlint.split(noise + real)
        self.assertEqual(dropped, noise)
        self.assertEqual(kept, real)

    def test_usage(self):
        self.assertEqual(actionlint.main([]), 2)
        self.assertEqual(actionlint.main(["actionlint"]), 2)
