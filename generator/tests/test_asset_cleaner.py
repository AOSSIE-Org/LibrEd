import json
import os
from unittest.mock import patch

from generator.src.asset_cleaner import process_stream_assets


def _write_structure(stream_dir, data):
    path = os.path.join(stream_dir, "structure.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return path


def _read_structure(stream_dir):
    with open(os.path.join(stream_dir, "structure.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def test_updates_structure_json_when_subject_slug_moves_file(tmp_path):
    """Moving a topic file to a canonical subject directory must update structure.json."""
    old_dir = tmp_path / "old-algo"
    old_dir.mkdir()
    old_md = old_dir / "graph.md"
    old_md.write_text("# Graph Theory\nO(V + E) \u2192 \u2208 P \u2264 n\u00b2\n", encoding="utf-8")

    _write_structure(
        tmp_path,
        {
            "stream": "cs",
            "subjects": [
                {
                    "name": "Algorithm",
                    "id": "cs_subj_1",
                    "slug": "old-algo",
                    "topics": [
                        {
                            "name": "Graph",
                            "id": "cs_subj_1_topic_1",
                            "slug": "graph",
                            "md_path": "old-algo/graph.md",
                            "questions": ["questions/2024/1/"],
                        }
                    ],
                }
            ],
        },
    )

    process_stream_assets(str(tmp_path))

    new_md = tmp_path / "algorithm" / "graph.md"
    assert not old_md.exists()
    assert new_md.exists()
    assert "\u2192 \u2208 P \u2264" in new_md.read_text(encoding="utf-8")

    updated = _read_structure(tmp_path)
    assert updated["subjects"][0]["slug"] == "algorithm"
    assert updated["subjects"][0]["topics"][0]["md_path"] == "algorithm/graph.md"
    assert (tmp_path / "structure.json.bak").exists()


def test_read_error_preserves_existing_file_and_does_not_delete_source(tmp_path):
    """A read failure must not overwrite target with 0 bytes or delete the source file."""
    old_dir = tmp_path / "old-subj"
    old_dir.mkdir()
    old_md = old_dir / "topic.md"
    old_md.write_text("# Important Theory Content\n", encoding="utf-8")

    _write_structure(
        tmp_path,
        {
            "stream": "cs",
            "subjects": [
                {
                    "name": "Operating",
                    "id": "cs_subj_1",
                    "slug": "old-subj",
                    "topics": [
                        {
                            "name": "Deadlock",
                            "id": "cs_subj_1_topic_1",
                            "slug": "deadlock",
                            "md_path": "old-subj/topic.md",
                            "questions": [],
                        }
                    ],
                }
            ],
        },
    )

    real_open = open

    def flaky_open(path, mode="r", *args, **kwargs):
        if os.path.abspath(str(path)) == os.path.abspath(str(old_md)) and "r" in mode:
            raise OSError("Simulated transient read error")
        return real_open(path, mode, *args, **kwargs)

    with patch("builtins.open", side_effect=flaky_open):
        process_stream_assets(str(tmp_path))

    assert old_md.exists()
    assert old_md.read_text(encoding="utf-8") == "# Important Theory Content\n"
    assert not (tmp_path / "operating" / "deadlock.md").exists()

    updated = _read_structure(tmp_path)
    assert updated["subjects"][0]["topics"][0]["md_path"] == "old-subj/topic.md"


def test_missing_source_file_does_not_wipe_existing_target(tmp_path):
    """When a topic's md_path does not exist, an existing file at target must not be wiped."""
    subj_dir = tmp_path / "algorithm"
    subj_dir.mkdir()
    existing_target = subj_dir / "graph.md"
    existing_target.write_text("# Existing content\n", encoding="utf-8")

    _write_structure(
        tmp_path,
        {
            "stream": "cs",
            "subjects": [
                {
                    "name": "Algorithm",
                    "id": "cs_subj_1",
                    "slug": "algorithm",
                    "topics": [
                        {
                            "name": "Graph",
                            "id": "cs_subj_1_topic_1",
                            "slug": "graph",
                            "md_path": "algorithm/missing.md",
                            "questions": [],
                        }
                    ],
                }
            ],
        },
    )

    process_stream_assets(str(tmp_path))
    assert existing_target.read_text(encoding="utf-8") == "# Existing content\n"


def test_disambiguates_colliding_long_topic_slugs_without_overwriting(tmp_path):
    """Distinct topics sharing the same 80-char truncated slug must not overwrite each other."""
    subj_dir = tmp_path / "theory-of-computation"
    subj_dir.mkdir()
    prefix = "regular expressions and finite automata context free grammars and push down automata "
    name_a = prefix + "part alpha"
    name_b = prefix + "part beta"

    file_a = subj_dir / "a.md"
    file_b = subj_dir / "b.md"
    file_a.write_text("# Topic Alpha\n", encoding="utf-8")
    file_b.write_text("# Topic Beta\n", encoding="utf-8")

    _write_structure(
        tmp_path,
        {
            "stream": "cs",
            "subjects": [
                {
                    "name": "Theory Of Computation",
                    "id": "cs_subj_1",
                    "slug": "theory-of-computation",
                    "topics": [
                        {
                            "name": name_a,
                            "id": "t1",
                            "slug": "a",
                            "md_path": "theory-of-computation/a.md",
                            "questions": ["q1"],
                        },
                        {
                            "name": name_b,
                            "id": "t2",
                            "slug": "b",
                            "md_path": "theory-of-computation/b.md",
                            "questions": ["q2"],
                        },
                    ],
                }
            ],
        },
    )

    process_stream_assets(str(tmp_path))

    updated = _read_structure(tmp_path)
    topics = updated["subjects"][0]["topics"]
    assert len(topics) == 2
    assert topics[0]["slug"] != topics[1]["slug"]
    assert len(topics[0]["slug"]) <= 80
    assert len(topics[1]["slug"]) <= 80

    content_0 = (tmp_path / topics[0]["md_path"]).read_text(encoding="utf-8")
    content_1 = (tmp_path / topics[1]["md_path"]).read_text(encoding="utf-8")
    assert {content_0, content_1} == {"# Topic Alpha\n", "# Topic Beta\n"}


def test_deduplicates_duplicate_path_forms_and_ignores_path_traversal(tmp_path):
    """Duplicate path forms are read once, and paths escaping stream_path are ignored."""
    outside_file = tmp_path / "outside.md"
    outside_file.write_text("DO NOT DELETE", encoding="utf-8")

    stream_dir = tmp_path / "cs"
    algo_dir = stream_dir / "algorithm"
    algo_dir.mkdir(parents=True)
    graph_md = algo_dir / "graph.md"
    graph_md.write_text("# Graph Body\n", encoding="utf-8")

    _write_structure(
        stream_dir,
        {
            "stream": "cs",
            "subjects": [
                {
                    "name": "Algorithm",
                    "id": "cs_subj_1",
                    "slug": "algorithm",
                    "topics": [
                        {
                            "name": "Graph",
                            "id": "t1",
                            "slug": "graph",
                            "md_path": "algorithm/graph.md",
                            "questions": ["q1"],
                        },
                        {
                            "name": "Graphs",
                            "id": "t2",
                            "slug": "graphs",
                            "md_path": "algorithm//graph.md",
                            "questions": ["q2"],
                        },
                        {
                            "name": "Graph",
                            "id": "t3",
                            "slug": "graph-escape",
                            "md_path": "../outside.md",
                            "questions": [],
                        },
                    ],
                }
            ],
        },
    )

    process_stream_assets(str(stream_dir))

    # Outside file must never be read or deleted.
    assert outside_file.exists()
    assert outside_file.read_text(encoding="utf-8") == "DO NOT DELETE"

    # Merged content must contain the single file only once (no duplicate concatenation).
    merged = graph_md.read_text(encoding="utf-8")
    assert merged.count("# Graph Body") == 1
    assert "DO NOT DELETE" not in merged


def test_handles_missing_topic_name_and_noop_clean_structure(tmp_path):
    """Topics missing 'name' do not raise KeyError; already-clean structures stay unmodified."""
    algo_dir = tmp_path / "algorithm"
    algo_dir.mkdir()
    (algo_dir / "topic-1.md").write_text("# Unnamed\n", encoding="utf-8")

    _write_structure(
        tmp_path,
        {
            "stream": "cs",
            "subjects": [
                {
                    "name": "Algorithm",
                    "id": "cs_subj_1",
                    "slug": "algorithm",
                    "topics": [
                        {
                            "id": "cs_subj_1_topic_1",
                            "slug": "topic-1",
                            "md_path": "algorithm/topic-1.md",
                            "questions": ["q1"],
                        }
                    ],
                }
            ],
        },
    )

    process_stream_assets(str(tmp_path))
    first_pass = _read_structure(tmp_path)
    assert first_pass["subjects"][0]["topics"][0]["slug"] == "topic-1"
    assert (tmp_path / "algorithm" / "topic-1.md").exists()

    # Second pass on an already-clean structure should be a no-op (no .bak regenerated).
    bak = tmp_path / "structure.json.bak"
    if bak.exists():
        bak.unlink()
    process_stream_assets(str(tmp_path))
    assert not bak.exists()


def test_merges_duplicate_topics_and_preserves_sources_on_write_failure(tmp_path):
    """Duplicate topics merge cleanly with UTF-8 content; write failures keep sources intact."""
    subj_dir = tmp_path / "algorithm"
    subj_dir.mkdir()
    (subj_dir / "graph.md").write_text("# Part 1 \u2192 BFS", encoding="utf-8")
    (subj_dir / "graphs.md").write_text("# Part 2 \u2192 DFS", encoding="utf-8")

    _write_structure(
        tmp_path,
        {
            "stream": "cs",
            "subjects": [
                {
                    "name": "Algorithms",
                    "id": "s1",
                    "slug": "algorithm",
                    "topics": [
                        {
                            "name": "Graph",
                            "id": "t1",
                            "slug": "graph",
                            "md_path": "algorithm/graph.md",
                            "questions": ["q2", "q1"],
                        },
                        {
                            "name": "Graphs",
                            "id": "t2",
                            "slug": "graphs",
                            "md_path": "algorithm/graphs.md",
                            "questions": ["q1", "q3"],
                        },
                    ],
                }
            ],
        },
    )

    # Simulate write failure first: neither source file may be deleted.
    with patch("generator.src.asset_cleaner._atomic_write_text", side_effect=OSError("disk full")):
        try:
            process_stream_assets(str(tmp_path))
        except OSError:
            pass
    assert (subj_dir / "graph.md").exists()
    assert (subj_dir / "graphs.md").exists()

    # Normal run merges both files, deduplicates questions, and removes old duplicate file.
    process_stream_assets(str(tmp_path))
    merged_md = (subj_dir / "graph.md").read_text(encoding="utf-8")
    assert "<!-- Source: Graph -->" in merged_md
    assert "<!-- Source: Graphs -->" in merged_md
    assert "# Part 1 \u2192 BFS" in merged_md
    assert "# Part 2 \u2192 DFS" in merged_md
    assert not (subj_dir / "graphs.md").exists()

    updated = _read_structure(tmp_path)
    assert updated["subjects"][0]["topics"][0]["questions"] == ["q1", "q2", "q3"]

