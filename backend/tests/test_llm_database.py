"""Opt-in integration test against an isolated, disposable PostgreSQL database."""

import asyncio
import os
import unittest
from uuid import uuid4
from unittest.mock import patch

from fastapi import HTTPException

from app.api.routes import llm
from app.db.session import initialize, pool


@unittest.skipUnless(os.getenv("LLM_TEST_DATABASE") == "1", "requires isolated PostgreSQL")
class ProviderDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        initialize()
        cls.user_a = {"id": uuid4()}
        cls.user_b = {"id": uuid4()}
        with pool.connection() as conn:
            for user in (cls.user_a, cls.user_b):
                conn.execute(
                    "INSERT INTO users (id, email, display_name, password_hash, role) VALUES (%s, %s, %s, %s, %s)",
                    (user["id"], f"{user['id']}@example.com", "Test", "unused", "user"),
                )

    @classmethod
    def tearDownClass(cls):
        with pool.connection() as conn:
            conn.execute("DELETE FROM users WHERE id IN (%s, %s)", (cls.user_a["id"], cls.user_b["id"]))
        pool.close()

    def test_persisted_turn_lifecycle_and_isolation(self):
        from app.api.routes import runs, threads

        user = {**self.user_a, "session_id": None}
        other = {**self.user_b, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread = threads.create_thread(threads.CreateThread(), user)
            thread_id = thread["id"]
            body = runs.TurnRequest(
                run_id=uuid4(),
                message_id=uuid4(),
                revision=0,
                provider="openai",
                model="example",
                content="Hello",
            )
            with patch.object(runs, "generate_response", return_value={"text": "Hi"}) as generate:
                result = runs.create_turn(thread_id, body, None, user)
                self.assertEqual(result["run"]["status"], "completed")
                self.assertEqual(result["revision"], 2)
                retry = runs.create_turn(thread_id, body, None, user)
                self.assertEqual(retry["run"]["status"], "completed")
                generate.assert_called_once()
                with self.assertRaises(HTTPException) as exc:
                    runs.create_turn(thread_id, body.model_copy(update={"content": "Different"}), None, user)
                self.assertEqual(exc.exception.status_code, 409)
                with self.assertRaises(HTTPException) as exc:
                    runs.get_run(thread_id, body.run_id, other)
                self.assertEqual(exc.exception.status_code, 404)
                history = threads.list_messages(thread_id, after=-1, limit=100, user=user)
                self.assertEqual(
                    [(item["role"], item["content"]) for item in history["messages"]],
                    [("user", "Hello"), ("assistant", "Hi")],
                )
                events = runs.get_run(thread_id, body.run_id, user)["events"]
                self.assertEqual([event["event_type"] for event in events], ["started", "completed"])

            failed = runs.TurnRequest(
                run_id=uuid4(),
                message_id=uuid4(),
                revision=2,
                provider="openai",
                model="example",
                content="Again",
            )
            with patch.object(runs, "generate_response", side_effect=HTTPException(502, "secret")):
                with self.assertRaises(HTTPException) as exc:
                    runs.create_turn(thread_id, failed, None, user)
                self.assertEqual(exc.exception.status_code, 502)
                self.assertNotIn("secret", str(exc.exception.detail))
            self.assertEqual(runs.get_run(thread_id, failed.run_id, user)["run"]["status"], "failed")

    def test_checkpoint_metadata_requires_owned_run_and_filters_state(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        from app.api.routes import runs, threads
        from app.services.checkpoint_access import CheckpointRunNotFound, list_checkpoint_metadata

        user = {**self.user_a, "session_id": None}
        other = {**self.user_b, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread_id = threads.create_thread(threads.CreateThread(), user)["id"]
            body = runs.TurnRequest(
                run_id=uuid4(), message_id=uuid4(), revision=0,
                provider="openai", model="example", content="private prompt",
            )
            runs.prepare_turn(thread_id, body, user)
            checkpoint_id = uuid4()
            snapshot = SimpleNamespace(
                metadata={"step": 1, "source": "loop", "secret": "private metadata"},
                config={"configurable": {"checkpoint_id": str(checkpoint_id)}},
                created_at="2026-01-01T00:00:00Z",
                values={"messages": ["private prompt"]},
            )
            graph = MagicMock()
            graph.get_state_history.return_value = [snapshot]

            with self.assertRaises(CheckpointRunNotFound):
                list_checkpoint_metadata(graph, other["id"], thread_id, body.run_id)
            graph.get_state_history.assert_not_called()

            metadata = list_checkpoint_metadata(graph, user["id"], thread_id, body.run_id, limit=1)
            self.assertEqual(metadata, [{
                "checkpoint_id": str(checkpoint_id),
                "step": 1,
                "source": "loop",
                "created_at": "2026-01-01T00:00:00Z",
            }])
            self.assertNotIn("private", str(metadata))
            graph.get_state_history.assert_called_once_with(
                {
                    "configurable": {
                        "thread_id": f"{user['id']}:{thread_id}:{body.run_id}"
                    },
                    "recursion_limit": 4,
                },
                limit=1,
            )
            for invalid_limit in (0, 51, True, "1"):
                with self.subTest(limit=invalid_limit), self.assertRaises(ValueError):
                    list_checkpoint_metadata(
                        graph, user["id"], thread_id, body.run_id, limit=invalid_limit
                    )
            with self.assertRaises(CheckpointRunNotFound):
                list_checkpoint_metadata(graph, user["id"], thread_id, uuid4())
            with self.assertRaises(CheckpointRunNotFound):
                list_checkpoint_metadata(graph, user["id"], uuid4(), body.run_id)
            graph.get_state_history.assert_called_once()

            snapshot.config["configurable"]["checkpoint_id"] = "not-a-uuid"
            with self.assertRaises(ValueError):
                list_checkpoint_metadata(graph, user["id"], thread_id, body.run_id)

    def test_checkpoint_metadata_with_postgres_saver(self):
        from langgraph.checkpoint.postgres import PostgresSaver

        from app.api.routes import runs, threads
        from app.services.checkpoint_access import CheckpointRunNotFound, list_checkpoint_metadata
        from app.services.checkpoint_graph import (
            build_checkpoint_graph,
            checkpoint_config,
            invoke_checkpoint_graph,
        )

        user = {**self.user_a, "session_id": None}
        other = {**self.user_b, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread_id = threads.create_thread(threads.CreateThread(), user)["id"]
            body = runs.TurnRequest(
                run_id=uuid4(), message_id=uuid4(), revision=0,
                provider="openai", model="example", content="private prompt",
            )
            runs.prepare_turn(thread_id, body, user)
            namespace = checkpoint_config(user["id"], thread_id, body.run_id)["configurable"]["thread_id"]
            with PostgresSaver.from_conn_string(os.environ["DATABASE_URL"]) as saver:
                # This test suite must only be run against a disposable database.
                saver.setup()
                try:
                    graph = build_checkpoint_graph(saver)
                    invoke_checkpoint_graph(
                        graph, user["id"], thread_id, body.run_id,
                        "private prompt", lambda _: "private response",
                    )
                    metadata = list_checkpoint_metadata(
                        graph, user["id"], thread_id, body.run_id, limit=1
                    )
                    self.assertEqual(len(metadata), 1)
                    self.assertEqual(
                        set(metadata[0]), {"checkpoint_id", "step", "source", "created_at"}
                    )
                    self.assertNotIn("private", str(metadata))
                    with self.assertRaises(CheckpointRunNotFound):
                        list_checkpoint_metadata(graph, other["id"], thread_id, body.run_id)
                finally:
                    saver.delete_thread(namespace)

    def test_agent_turn_authorization_and_idempotency(self):
        from langchain_core.messages import AIMessage
        from app.api.routes import runs, threads

        user = {**self.user_a, "session_id": None}
        other = {**self.user_b, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread_id = threads.create_thread(threads.CreateThread(), user)["id"]
            body = runs.TurnRequest(
                run_id=uuid4(), message_id=uuid4(), revision=0,
                provider="vertex_dev", model=runs.VERTEX_MODEL, content="What time is it?",
            )
            with patch.object(runs, "vertex_allowed", return_value=False), \
                 patch("google.auth.default") as adc:
                with self.assertRaises(HTTPException) as error:
                    runs.create_agent_turn(thread_id, body, other)
                self.assertEqual(error.exception.status_code, 403)
                adc.assert_not_called()

            with patch.object(runs, "vertex_allowed", return_value=True), \
                 patch("google.auth.default", return_value=(object(), None)), \
                 patch("app.services.vertex_agent.VertexAgentModel") as model, \
                 patch("app.services.react_graph.run_agent", return_value={"messages": [AIMessage(content="Mock answer")]}) as agent:
                with self.assertRaises(HTTPException) as error:
                    runs.create_agent_turn(thread_id, body, other)
                self.assertEqual(error.exception.status_code, 404)
                result = runs.create_agent_turn(thread_id, body, user)
                self.assertEqual(result["run"]["status"], "completed")
                self.assertEqual(result["revision"], 2)
                retry = runs.create_agent_turn(thread_id, body, user)
                self.assertEqual(retry["run"]["status"], "completed")
                agent.assert_called_once()
                model.return_value.close.assert_called_once()
                history = threads.list_messages(thread_id, after=-1, limit=100, user=user)
                self.assertEqual(
                    [(m["role"], m["content"]) for m in history["messages"]],
                    [("user", "What time is it?"), ("assistant", "Mock answer")],
                )

    def test_stream_storage_completion_and_cancellation(self):
        from app.api.routes import runs, threads
        from app.services import stream_store

        user = {**self.user_a, "session_id": None}
        other = {**self.user_b, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread_id = threads.create_thread(threads.CreateThread(), user)["id"]
            first = runs.TurnRequest(
                run_id=uuid4(), message_id=uuid4(), revision=0,
                provider="vertex_dev", model="example", content="Hello",
            )
            existing, history = runs.prepare_turn(thread_id, first, user)
            self.assertIsNone(existing)
            self.assertEqual([message.content for message in history], ["Hello"])
            self.assertFalse(stream_store.append_chunk(thread_id, first.run_id, other["id"], "bad"))
            self.assertTrue(stream_store.append_chunk(thread_id, first.run_id, user["id"], "Hello"))
            self.assertTrue(stream_store.append_chunk(thread_id, first.run_id, user["id"], " world"))
            self.assertTrue(stream_store.complete_stream(thread_id, first.run_id, user["id"]))
            self.assertFalse(stream_store.complete_stream(thread_id, first.run_id, user["id"]))
            self.assertFalse(stream_store.append_chunk(thread_id, first.run_id, user["id"], "late"))
            result = runs.get_run(thread_id, first.run_id, user)
            self.assertEqual(result["run"]["status"], "completed")
            self.assertEqual(
                [event["event_type"] for event in result["events"]],
                ["started", "token", "token", "completed"],
            )
            history = threads.list_messages(thread_id, after=-1, limit=100, user=user)
            self.assertEqual(history["revision"], 2)
            self.assertEqual(history["messages"][-1]["content"], "Hello world")

            second = runs.TurnRequest(
                run_id=uuid4(), message_id=uuid4(), revision=2,
                provider="vertex_dev", model="example", content="Next",
            )
            runs.prepare_turn(thread_id, second, user)
            with self.assertRaises(ValueError):
                stream_store.append_chunk(thread_id, second.run_id, user["id"], "x" * 4097)
            self.assertTrue(stream_store.append_chunk(thread_id, second.run_id, user["id"], "partial"))
            cancelled = runs.cancel_run(thread_id, second.run_id, user)["run"]
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertIsNotNone(cancelled["output_message_id"])
            self.assertEqual(
                runs.cancel_run(thread_id, second.run_id, user)["run"]["output_message_id"],
                cancelled["output_message_id"],
            )
            saved = threads.list_messages(thread_id, after=-1, limit=100, user=user)
            self.assertEqual(saved["revision"], 4)
            self.assertEqual(saved["messages"][-1]["content"], "partial")
            self.assertTrue(saved["messages"][-1]["stopped"])
            self.assertEqual(sum(m["content"] == "partial" for m in saved["messages"]), 1)
            self.assertFalse(stream_store.append_chunk(thread_id, second.run_id, user["id"], "late"))
            self.assertFalse(stream_store.complete_stream(thread_id, second.run_id, user["id"]))
            self.assertFalse(stream_store.fail_stream(thread_id, second.run_id, user["id"]))
            self.assertEqual(
                [event["event_type"] for event in runs.get_run(thread_id, second.run_id, user)["events"]],
                ["started", "token", "cancelled"],
            )

            third = runs.TurnRequest(
                run_id=uuid4(), message_id=uuid4(), revision=4,
                provider="vertex_dev", model="example", content="Expire",
            )
            runs.prepare_turn(thread_id, third, user)
            self.assertTrue(stream_store.append_chunk(thread_id, third.run_id, user["id"], "partial"))
            with pool.connection() as conn:
                conn.execute(
                    "UPDATE chat_runs SET updated_at = now() - interval '6 minutes' WHERE thread_id = %s AND id = %s",
                    (thread_id, third.run_id),
                )
            expired = runs.get_run(thread_id, third.run_id, user)
            self.assertEqual(expired["run"]["error_code"], "run_expired")
            self.assertEqual(
                [event["event_type"] for event in expired["events"]],
                ["started", "token", "expired"],
            )
            self.assertFalse(stream_store.append_chunk(thread_id, third.run_id, user["id"], "late"))

    def test_stream_executor_persists_output_and_fences_cancellation(self):
        from app.api.routes import runs, threads
        from app.services import stream_executor

        user = {**self.user_a, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread_id = threads.create_thread(threads.CreateThread(), user)["id"]
            first = runs.TurnRequest(
                run_id=uuid4(), message_id=uuid4(), revision=0,
                provider="vertex_dev", model="example", content="Hello",
            )
            _, history = runs.prepare_turn(thread_id, first, user)

            async def provider(_messages):
                yield "Hello"
                yield " world"

            asyncio.run(stream_executor.execute_stream(
                thread_id, first.run_id, user["id"],
                [message.model_dump() for message in history], provider,
            ))
            result = runs.get_run(thread_id, first.run_id, user)
            self.assertEqual(result["run"]["status"], "completed")
            self.assertEqual(
                [event["event_type"] for event in result["events"]],
                ["started", "token", "token", "completed"],
            )
            messages = threads.list_messages(thread_id, after=-1, limit=100, user=user)
            self.assertEqual(messages["messages"][-1]["content"], "Hello world")

            second = runs.TurnRequest(
                run_id=uuid4(), message_id=uuid4(), revision=2,
                provider="vertex_dev", model="example", content="Cancel",
            )
            _, history = runs.prepare_turn(thread_id, second, user)
            closed = []

            async def exercise_cancelled_stream():
                first_saved = asyncio.Event()
                loop = asyncio.get_running_loop()
                original_append = stream_executor.stream_store.append_chunk

                def save_and_signal(*args):
                    saved = original_append(*args)
                    if saved:
                        loop.call_soon_threadsafe(first_saved.set)
                    return saved

                async def cancelled_provider(_messages):
                    try:
                        yield "partial"
                        await asyncio.wait_for(first_saved.wait(), timeout=2)
                        await asyncio.to_thread(runs.cancel_run, thread_id, second.run_id, user)
                        yield "late"
                    finally:
                        closed.append(True)

                with patch.object(stream_executor.stream_store, "append_chunk", side_effect=save_and_signal):
                    await stream_executor.execute_stream(
                        thread_id, second.run_id, user["id"],
                        [message.model_dump() for message in history], cancelled_provider,
                    )

            asyncio.run(exercise_cancelled_stream())
            result = runs.get_run(thread_id, second.run_id, user)
            self.assertEqual(result["run"]["status"], "cancelled")
            self.assertEqual(
                [event["event_type"] for event in result["events"]],
                ["started", "token", "cancelled"],
            )
            self.assertEqual(closed, [True])

    def test_cancelled_run_rejects_late_provider_response(self):
        from app.api.routes import runs, threads

        user = {**self.user_a, "session_id": None}
        other = {**self.user_b, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread_id = threads.create_thread(threads.CreateThread(), user)["id"]
            body = runs.TurnRequest(
                run_id=uuid4(),
                message_id=uuid4(),
                revision=0,
                provider="openai",
                model="example",
                content="Hello",
            )

            def cancel_during_generation(*_args):
                with self.assertRaises(HTTPException) as error:
                    runs.cancel_run(thread_id, body.run_id, other)
                self.assertEqual(error.exception.status_code, 404)
                self.assertEqual(runs.cancel_run(thread_id, body.run_id, user)["run"]["status"], "cancelled")
                self.assertEqual(runs.cancel_run(thread_id, body.run_id, user)["run"]["status"], "cancelled")
                return {"text": "Late response"}

            with patch.object(runs, "generate_response", side_effect=cancel_during_generation):
                response = runs.create_turn(thread_id, body, None, user)
            self.assertEqual(response.status_code, 409)
            result = runs.get_run(thread_id, body.run_id, user)
            self.assertEqual(result["run"]["status"], "cancelled")
            self.assertEqual([event["event_type"] for event in result["events"]], ["started", "cancelled"])
            history = threads.list_messages(thread_id, after=-1, limit=100, user=user)
            self.assertEqual([message["role"] for message in history["messages"]], ["user"])

    def test_expired_run_rejects_late_provider_response(self):
        from app.api.routes import runs, threads

        user = {**self.user_a, "session_id": None}
        with patch.object(threads, "enforce_rate_limit"), patch.object(runs, "enforce_rate_limit"):
            thread = threads.create_thread(threads.CreateThread(), user)
            thread_id = thread["id"]
            body = runs.TurnRequest(
                run_id=uuid4(),
                message_id=uuid4(),
                revision=0,
                provider="openai",
                model="example",
                content="Hello",
            )

            def delayed_response(*args):
                with pool.connection() as conn:
                    conn.execute(
                        "UPDATE chat_runs SET updated_at = now() - interval '6 minutes' WHERE thread_id = %s AND id = %s",
                        (thread_id, body.run_id),
                    )
                return {"text": "Too late"}

            with patch.object(runs, "generate_response", side_effect=delayed_response):
                response = runs.create_turn(thread_id, body, None, user)
            self.assertEqual(response.status_code, 409)
            run = runs.get_run(thread_id, body.run_id, user)
            self.assertEqual(run["run"]["status"], "failed")
            self.assertEqual(run["run"]["error_code"], "run_expired")
            self.assertEqual([event["event_type"] for event in run["events"]], ["started", "expired"])
            history = threads.list_messages(thread_id, after=-1, limit=100, user=user)
            self.assertEqual([message["role"] for message in history["messages"]], ["user"])

    def test_encrypted_storage_update_and_user_isolation(self):
        with patch.object(llm, "enforce_rate_limit"):
            first = llm.ProviderSettings(api_key="fake-test-secret", models=["model-a"])
            result = llm.save_provider("openai", first, self.user_a)
            self.assertNotIn("fake-test-secret", str(result))
            self.assertEqual(llm.list_providers(self.user_b), {"providers": []})

            with pool.connection() as conn:
                row = conn.execute(
                    "SELECT encrypted_api_key FROM llm_provider_settings WHERE user_id = %s AND provider = %s",
                    (self.user_a["id"], "openai"),
                ).fetchone()
            self.assertNotIn("fake-test-secret", row["encrypted_api_key"])

            llm.save_provider("openai", llm.ProviderSettings(models=["model-b"]), self.user_a)
            with pool.connection() as conn:
                updated = conn.execute(
                    "SELECT encrypted_api_key, models FROM llm_provider_settings WHERE user_id = %s AND provider = %s",
                    (self.user_a["id"], "openai"),
                ).fetchone()
            self.assertEqual(updated["encrypted_api_key"], row["encrypted_api_key"])
            self.assertEqual(updated["models"], ["model-b"])

            request = llm.GenerationRequest(
                provider="openai", model="model-b", messages=[{"role": "user", "content": "hello"}]
            )
            with self.assertRaises(HTTPException):
                llm.generate_response(request, None, self.user_b)
            with patch.object(llm, "generate", return_value="fake response") as generate:
                self.assertEqual(llm.generate_response(request, None, self.user_a), {"text": "fake response"})
                self.assertEqual(generate.call_args.args[2], "fake-test-secret")

            llm.delete_provider("openai", self.user_b)
            self.assertEqual(len(llm.list_providers(self.user_a)["providers"]), 1)
            llm.delete_provider("openai", self.user_a)
            self.assertEqual(llm.list_providers(self.user_a), {"providers": []})


if __name__ == "__main__":
    unittest.main()
