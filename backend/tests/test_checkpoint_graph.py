"""Checkpoint prototype tests against a disposable PostgreSQL database."""

import os
import unittest
from uuid import uuid4

from langgraph.checkpoint.postgres import PostgresSaver

from app.services.checkpoint_graph import (
    build_checkpoint_graph,
    checkpoint_config,
    invoke_checkpoint_graph,
)


class CheckpointConfigTests(unittest.TestCase):
    def test_identifiers_are_scoped_and_validated(self):
        user_id, thread_id, run_id = uuid4(), uuid4(), uuid4()
        config = checkpoint_config(user_id, thread_id, run_id)
        self.assertEqual(
            config["configurable"]["thread_id"], f"{user_id}:{thread_id}:{run_id}"
        )
        with self.assertRaises(ValueError):
            checkpoint_config(str(user_id), thread_id, run_id)


@unittest.skipUnless(os.getenv("LLM_TEST_DATABASE") == "1", "requires disposable PostgreSQL")
class PostgresCheckpointTests(unittest.TestCase):
    def test_checkpoint_history_persists_and_namespaces_are_distinct(self):
        user_id, thread_id, run_id = uuid4(), uuid4(), uuid4()
        other_user, other_run = uuid4(), uuid4()
        config = checkpoint_config(user_id, thread_id, run_id)
        namespace = config["configurable"]["thread_id"]
        connection_string = os.environ["DATABASE_URL"]

        with PostgresSaver.from_conn_string(connection_string) as saver:
            # setup applies library migrations and must only target this disposable database.
            saver.setup()
            try:
                graph = build_checkpoint_graph(saver)
                result = invoke_checkpoint_graph(
                    graph, user_id, thread_id, run_id, "Hello", lambda _: "Mock answer"
                )
                self.assertEqual(result["messages"][-1].content, "Mock answer")
                history = list(graph.get_state_history(config))
                self.assertGreaterEqual(len(history), 2)
                self.assertEqual(history[0].values["messages"][-1].content, "Mock answer")

                other_config = checkpoint_config(other_user, thread_id, run_id)
                other_run_config = checkpoint_config(user_id, thread_id, other_run)
                self.assertEqual(list(graph.get_state_history(other_config)), [])
                self.assertEqual(list(graph.get_state_history(other_run_config)), [])
            finally:
                saver.delete_thread(namespace)

        # A new database connection can still read persisted checkpoints before deletion
        # is exercised in a separate run, demonstrating cross-connection persistence.
        another_run = uuid4()
        another_config = checkpoint_config(user_id, thread_id, another_run)
        another_namespace = another_config["configurable"]["thread_id"]
        try:
            with PostgresSaver.from_conn_string(connection_string) as saver:
                graph = build_checkpoint_graph(saver)
                invoke_checkpoint_graph(
                    graph, user_id, thread_id, another_run, "Again", lambda _: "Saved"
                )
            with PostgresSaver.from_conn_string(connection_string) as saver:
                graph = build_checkpoint_graph(saver)
                self.assertEqual(
                    graph.get_state(another_config).values["messages"][-1].content, "Saved"
                )
        finally:
            with PostgresSaver.from_conn_string(connection_string) as saver:
                saver.delete_thread(another_namespace)


if __name__ == "__main__":
    unittest.main()
