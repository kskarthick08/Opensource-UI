"""Database-free tests for the internal checkpoint metadata helper."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.services.checkpoint_access import CheckpointRunNotFound, list_checkpoint_metadata


class CheckpointMetadataTests(unittest.TestCase):
    def setUp(self):
        self.user_id, self.thread_id, self.run_id = uuid4(), uuid4(), uuid4()
        self.checkpoint_id = uuid4()
        self.graph = MagicMock()
        self.graph.get_state_history.return_value = [
            SimpleNamespace(
                metadata={"step": 2, "source": "loop", "secret": "private"},
                config={"configurable": {"checkpoint_id": str(self.checkpoint_id)}},
                created_at="2026-01-01T00:00:00Z",
                values={"messages": ["private"]},
            )
        ]
        self.pool_patcher = patch("app.services.checkpoint_access.pool")
        self.pool = self.pool_patcher.start()
        self.addCleanup(self.pool_patcher.stop)
        self.conn = self.pool.connection.return_value.__enter__.return_value
        self.conn.execute.return_value.fetchone.return_value = {"id": self.run_id}

    def test_returns_only_allowlisted_metadata(self):
        result = list_checkpoint_metadata(
            self.graph, self.user_id, self.thread_id, self.run_id, limit=1
        )
        self.assertEqual(result, [{
            "checkpoint_id": str(self.checkpoint_id),
            "step": 2,
            "source": "loop",
            "created_at": "2026-01-01T00:00:00Z",
        }])
        self.conn.execute.assert_called_once()
        query, parameters = self.conn.execute.call_args.args
        self.assertIn("t.user_id = %s", query)
        self.assertIn("r.thread_id = %s", query)
        self.assertIn("r.id = %s", query)
        self.assertIn("FOR SHARE OF r, t", query)
        self.assertEqual(parameters, (self.run_id, self.thread_id, self.user_id))
        self.graph.get_state_history.assert_called_once_with(
            {
                "configurable": {
                    "thread_id": f"{self.user_id}:{self.thread_id}:{self.run_id}"
                },
                "recursion_limit": 4,
            },
            limit=1,
        )

    def test_unowned_run_does_not_read_graph(self):
        self.conn.execute.return_value.fetchone.return_value = None
        with self.assertRaises(CheckpointRunNotFound):
            list_checkpoint_metadata(self.graph, self.user_id, self.thread_id, self.run_id)
        self.graph.get_state_history.assert_not_called()

    def test_invalid_limits_do_not_access_database(self):
        for limit in (0, 51, True, "1"):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                list_checkpoint_metadata(
                    self.graph, self.user_id, self.thread_id, self.run_id, limit=limit
                )
        self.pool.connection.assert_not_called()

    def test_unrecognized_metadata_is_not_returned(self):
        snapshot = self.graph.get_state_history.return_value[0]
        snapshot.metadata = {"step": True, "source": ["untrusted"]}
        result = list_checkpoint_metadata(self.graph, self.user_id, self.thread_id, self.run_id)
        self.assertIsNone(result[0]["step"])
        self.assertIsNone(result[0]["source"])

    def test_invalid_timestamps_are_filtered(self):
        snapshot = self.graph.get_state_history.return_value[0]
        for timestamp in ("private", "2026-01-01T00:00:00", "x" * 41, None):
            with self.subTest(timestamp=timestamp):
                snapshot.created_at = timestamp
                result = list_checkpoint_metadata(
                    self.graph, self.user_id, self.thread_id, self.run_id
                )
                self.assertIsNone(result[0]["created_at"])

    def test_malformed_checkpoint_id_is_rejected(self):
        self.graph.get_state_history.return_value[0].config["configurable"]["checkpoint_id"] = "invalid"
        with self.assertRaises(ValueError):
            list_checkpoint_metadata(self.graph, self.user_id, self.thread_id, self.run_id)


if __name__ == "__main__":
    unittest.main()
