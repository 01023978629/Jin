"""자료 안에 적힌 글로 찾습니다. 두 글자 낱말(누수, 욕실)도 찾도록 글을 두 글자씩 잘라 넣습니다."""

import re
import sqlite3


def pairs(text: str) -> str:
    words = re.findall(r"\w+", text.lower())
    return " ".join(w[i : i + 2] for w in words for i in range(max(len(w) - 1, 1)))


class Inside:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        columns = "path UNINDEXED, body UNINDEXED, cut"
        self.db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS inside USING fts5({columns})")

    def put(self, path: str, body: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM inside WHERE path = ?", (path,))
            self.db.execute("INSERT INTO inside VALUES (?, ?, ?)", (path, body, pairs(body)))

    def drop(self, path: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM inside WHERE path = ?", (path,))

    def find(self, words: str, allowed, most=20) -> list[tuple[str, str]]:
        """allowed(path): 묻는 직원이 그 자료를 읽어도 되는지. 안 되는 것은 이름도 주지 않습니다."""
        asked = [f'"{pairs(w)}"' for w in re.findall(r"\w+", words)]
        if not asked:
            return []
        rows = self.db.execute(
            "SELECT path, body FROM inside WHERE cut MATCH ? ORDER BY rank", (" AND ".join(asked),)
        )
        first = re.findall(r"\w+", words.lower())[0]
        found = []
        for path, body in rows:
            if allowed(path):
                at = max(body.lower().find(first) - 20, 0)
                found.append((path, " ".join(body[at : at + 80].split())))
                if len(found) == most:
                    break
        return found
