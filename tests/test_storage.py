"""4 threads x 50 writes to state, vault and plan. Nothing may be lost."""

import sys
import tempfile
import threading
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import config
from agent import storage


def test_concurrent_writes():
    threads_n = 4
    writes_each = 50
    expected = threads_n * writes_each
    errors = []

    with tempfile.TemporaryDirectory() as folder:
        previous = config.DATA_DIR
        config.DATA_DIR = Path(folder)
        try:
            def worker(thread_id):
                try:
                    for n in range(writes_each):
                        key = f"t{thread_id}_{n}"
                        storage.update_state(**{key: n})
                        storage.add_document(
                            doc_type="other",
                            title=key,
                            file_path=f"files/{key}.pdf",
                        )
                        with storage.edit_plan() as plan:
                            plan.setdefault("steps", []).append({"id": key})
                except Exception as exc:
                    errors.append(exc)

            threads = [
                threading.Thread(target=worker, args=(i,)) for i in range(threads_n)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            assert not errors, errors

            state = storage.get_state()
            documents = storage.list_documents()
            steps = storage.get_plan()["steps"]
            state_keys = set(state)
            doc_titles = {doc["title"] for doc in documents}
            step_ids = {step["id"] for step in steps}

            assert len(state) == expected, len(state)
            assert len(state_keys) == expected
            assert len(documents) == expected, len(documents)
            assert len(doc_titles) == expected
            assert len(steps) == expected, len(steps)
            assert len(step_ids) == expected

            for thread_id in range(threads_n):
                for n in range(writes_each):
                    key = f"t{thread_id}_{n}"
                    assert state[key] == n
                    assert key in doc_titles
                    assert key in step_ids
        finally:
            config.DATA_DIR = previous

    print(
        f"OK: {threads_n} threads x {writes_each} writes — "
        f"state {expected}, vault {expected}, plan steps {expected}, nothing lost"
    )


if __name__ == "__main__":
    test_concurrent_writes()
