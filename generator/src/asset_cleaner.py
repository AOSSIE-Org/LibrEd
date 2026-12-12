import os
import json
import shutil
import tempfile
from generator.src.text_utils import normalize_subtopic, slugify


def _is_within_dir(base_dir, target_path):
    """Return True if target_path resolves strictly inside base_dir (including symlinks)."""
    base_real = os.path.realpath(base_dir)
    target_real = os.path.realpath(target_path)
    try:
        return os.path.commonpath([base_real, target_real]) == base_real and target_real != base_real
    except ValueError:
        return False


def _same_path(path_a, path_b):
    """Return True if two paths refer to the same file/directory (handles case-insensitive FS)."""
    abs_a = os.path.abspath(path_a)
    abs_b = os.path.abspath(path_b)
    if os.path.normcase(abs_a) == os.path.normcase(abs_b):
        return True
    try:
        return os.path.exists(abs_a) and os.path.exists(abs_b) and os.path.samefile(abs_a, abs_b)
    except OSError:
        return False


def _unique_slug(base_slug, used_slugs, fallback_prefix, index, max_len=80):
    """Ensure a non-empty slug that does not collide with already-used slugs."""
    candidate = (base_slug or f"{fallback_prefix}-{index}")[:max_len].strip("-")
    if not candidate:
        candidate = f"{fallback_prefix}-{index}"
    if candidate not in used_slugs:
        used_slugs.add(candidate)
        return candidate

    suffix_num = 2
    while True:
        suffix = f"-{suffix_num}"
        trimmed = candidate[: max_len - len(suffix)].rstrip("-")
        if not trimmed:
            trimmed = f"{fallback_prefix}-{index}"
        disambiguated = f"{trimmed}{suffix}"
        if disambiguated not in used_slugs:
            used_slugs.add(disambiguated)
            return disambiguated
        suffix_num += 1


def _atomic_write_text(path, content):
    """Write UTF-8 text atomically via a temporary file in the target directory."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent, prefix=".tmp_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def process_stream_assets(stream_path):
    """
    Cleans up duplicate subtopics in the given stream assets directory.
    Merges duplicates based on normalized names.
    """
    structure_path = os.path.join(stream_path, "structure.json")
    if not os.path.exists(structure_path):
        print(f"Skipping {stream_path} (no structure.json)")
        return

    print(f"Processing {structure_path}...")
    try:
        with open(structure_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"Error reading {structure_path}: {e}")
        return

    subjects = data.get("subjects", [])
    stream_alias = data.get("stream", "stream")

    # Deduplicate and normalize SUBJECTS first
    normalized_subjects = {}
    for subj in subjects:
        raw_name = subj.get("name", "")
        norm_name = normalize_subtopic(raw_name)  # Reuse for subjects
        if not norm_name:
            norm_name = raw_name

        if norm_name not in normalized_subjects:
            normalized_subjects[norm_name] = []
        normalized_subjects[norm_name].append(subj)

    merged_subjects = []
    used_subj_slugs = set()
    subj_idx = 0

    # Process each merged subject group
    for norm_subj_name in sorted(normalized_subjects.keys()):
        subj_group = normalized_subjects[norm_subj_name]
        subj_idx += 1

        # Determine canonical subject name and unique slug
        display_subj_name = norm_subj_name.title()
        canonical_subj_slug = _unique_slug(
            slugify(display_subj_name, normalize=True),
            used_subj_slugs,
            "subject",
            subj_idx,
        )
        new_subj_id = f"{stream_alias}_subj_{subj_idx}"

        # Merge topics from all subjects in this group
        all_topics = []
        for s in subj_group:
            all_topics.extend(s.get("topics", []))

        # Group topics by normalized topic name
        topic_groups = {}
        for topic in all_topics:
            raw_t_name = topic.get("name", "")
            norm_t_name = normalize_subtopic(raw_t_name)
            if not norm_t_name:
                norm_t_name = raw_t_name

            if norm_t_name not in topic_groups:
                topic_groups[norm_t_name] = []
            topic_groups[norm_t_name].append(topic)

        new_topics = []
        used_topic_slugs = set()
        topic_count = 0

        for norm_t_name in sorted(topic_groups.keys()):
            t_group = topic_groups[norm_t_name]
            topic_count += 1
            display_t_name = norm_t_name.title()
            new_t_slug = _unique_slug(
                slugify(display_t_name, normalize=True),
                used_topic_slugs,
                "topic",
                topic_count,
            )

            # Merge questions
            all_questions = set()
            for t in t_group:
                all_questions.update(t.get("questions", []))

            # Merge content & move files safely
            content_parts = []
            files_read = {}
            read_errors = []

            new_rel_path = f"{canonical_subj_slug}/{new_t_slug}.md"
            new_abs_path = os.path.abspath(os.path.join(stream_path, new_rel_path))

            for t in t_group:
                old_rel_path = t.get("md_path")
                if not old_rel_path:
                    continue

                old_abs_path = os.path.abspath(os.path.join(stream_path, old_rel_path))
                if not _is_within_dir(stream_path, old_abs_path):
                    print(f"Skipping out-of-bounds path: {old_rel_path}")
                    continue

                norm_key = os.path.normcase(old_abs_path)
                if os.path.exists(old_abs_path) and norm_key not in files_read:
                    try:
                        with open(old_abs_path, "r", encoding="utf-8") as f:
                            c = f.read()
                            if len(t_group) > 1:
                                source_name = t.get("name", old_rel_path)
                                content_parts.append(f"<!-- Source: {source_name} -->\n{c}")
                            else:
                                content_parts.append(c)
                        files_read[norm_key] = (old_abs_path, old_rel_path)
                    except Exception as e:
                        print(f"Error reading {old_abs_path}: {e}")
                        read_errors.append(old_rel_path)

            def _first_existing_rel_path():
                for item in t_group:
                    rel = item.get("md_path")
                    if not rel:
                        continue
                    abs_p = os.path.abspath(os.path.join(stream_path, rel))
                    if _is_within_dir(stream_path, abs_p) and os.path.exists(abs_p):
                        return rel
                return new_rel_path

            final_rel_path = new_rel_path
            if read_errors:
                # Preserve untouched source files rather than overwriting with truncated/empty data.
                final_rel_path = _first_existing_rel_path()
            elif content_parts:
                merged_content = "\n\n---\n\n".join(content_parts)
                write_needed = True
                if os.path.exists(new_abs_path):
                    try:
                        with open(new_abs_path, "r", encoding="utf-8") as existing:
                            if existing.read() == merged_content:
                                write_needed = False
                    except Exception:
                        write_needed = True

                write_ok = True
                if write_needed:
                    try:
                        _atomic_write_text(new_abs_path, merged_content)
                    except Exception as e:
                        write_ok = False
                        print(f"Error writing {new_abs_path}: {e}")

                # Only remove old source files after target content is safely on disk
                if write_ok:
                    for old_abs_path, old_rel_path in files_read.values():
                        if not _same_path(old_abs_path, new_abs_path) and os.path.exists(old_abs_path):
                            try:
                                os.remove(old_abs_path)
                                print(f"Deleted old file: {old_rel_path}")
                            except Exception as e:
                                print(f"Could not delete {old_rel_path}: {e}")
                else:
                    final_rel_path = _first_existing_rel_path()

            new_topic_id = f"{new_subj_id}_topic_{topic_count}"
            new_topics.append(
                {
                    "name": display_t_name,
                    "id": new_topic_id,
                    "slug": new_t_slug,
                    "md_path": final_rel_path,
                    "questions": sorted(list(all_questions)),
                }
            )

            if len(t_group) > 1:
                print(
                    f"Merged {len(t_group)} topics into '{display_t_name}' (Subject: {display_subj_name})"
                )

        if len(subj_group) > 1:
            print(f"Merged {len(subj_group)} subjects into '{display_subj_name}'")
        elif subj_group[0].get("name", "") != display_subj_name:
            print(f"Renamed subject '{subj_group[0].get('name', '')}' to '{display_subj_name}'")

        merged_subjects.append(
            {
                "name": display_subj_name,
                "id": new_subj_id,
                "slug": canonical_subj_slug,
                "topics": new_topics,
            }
        )

        # Cleanup empty subject folders inside stream_path
        new_dir = os.path.abspath(os.path.join(stream_path, canonical_subj_slug))
        for s in subj_group:
            old_slug = s.get("slug")
            if old_slug and old_slug != canonical_subj_slug:
                old_dir = os.path.abspath(os.path.join(stream_path, old_slug))
                if (
                    _is_within_dir(stream_path, old_dir)
                    and not _same_path(old_dir, new_dir)
                    and os.path.exists(old_dir)
                ):
                    try:
                        os.rmdir(old_dir)  # Only removes if empty
                        print(f"Removed empty subject dir: {old_slug}")
                    except OSError:
                        pass  # Directory not empty

    modified = merged_subjects != subjects
    data["subjects"] = merged_subjects

    if modified:
        shutil.copy(structure_path, structure_path + ".bak")
        _atomic_write_text(structure_path, json.dumps(data, indent=2))
        print(f"Updated {structure_path}")
    else:
        print(f"No changes for {structure_path}")


def clean_all_assets(assets_dir):
    if not os.path.exists(assets_dir):
        print(f"Assets directory not found: {assets_dir}")
        return

    streams = [d for d in os.listdir(assets_dir) if os.path.isdir(os.path.join(assets_dir, d))]
    for stream in streams:
        process_stream_assets(os.path.join(assets_dir, stream))
