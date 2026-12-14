import unittest
from clu.run.__main__ import build_parser


class CliResumeTests(unittest.TestCase):
    def test_resume_selector_alias_is_not_legacy_history_resume(self):
        args = build_parser().parse_args(["--resume", "some task"])
        self.assertEqual(args.resume_session, "some task")
        self.assertFalse(args.resume_file)

    def test_legacy_jsonl_resume_has_own_spelling(self):
        args = build_parser().parse_args(["--session-file", "history.jsonl", "--resume-file"])
        self.assertTrue(args.resume_file)
        self.assertIsNone(args.resume_session)

    def test_version_and_session_search_options_parse(self):
        args = build_parser().parse_args(["--search-sessions", "auth"])
        self.assertEqual(args.search_sessions, "auth")
