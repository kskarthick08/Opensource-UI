"""Tests for splitting streamed inline reasoning tags."""

import pytest
from app.stream.think_splitter import ThinkSplitter


def collect(chunks):
    splitter = ThinkSplitter()
    output = []
    for chunk in chunks:
        output.extend(splitter.feed(chunk))
    output.extend(splitter.flush())
    combined = {"token": "", "thinking": ""}
    for kind, text in output:
        combined[kind] += text
    return combined


TEXT = "Before <think>private reasoning</think> after <think>more</think> end"


@pytest.mark.parametrize("position", range(len(TEXT) + 1))
def test_every_single_chunk_boundary(position):
    assert collect([TEXT[:position], TEXT[position:]]) == {
        "token": "Before  after  end",
        "thinking": "private reasoningmore",
    }


def test_character_by_character():
    assert collect(TEXT) == {"token": "Before  after  end", "thinking": "private reasoningmore"}


def test_unfinished_tag_is_not_lost():
    assert collect(["visible <thi"]) == {"token": "visible <thi", "thinking": ""}


def test_unfinished_closing_tag_stays_in_thinking():
    assert collect(["<think>reasoning </thi"]) == {"token": "", "thinking": "reasoning </thi"}


def test_empty_chunks_and_partial_prefix():
    assert collect(["", "hello <", "", "not-a-tag"]) == {
        "token": "hello <not-a-tag",
        "thinking": "",
    }
