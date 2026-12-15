from __future__ import annotations

import re
from pathlib import Path

from rank_bm25 import BM25Okapi


def tokenize(text: str):
    """按英文词和中文相邻二元词组生成检索词。"""
    tokens = []
    for word in re.findall(r"[a-z0-9_.+-]+|[\u4e00-\u9fff]+", text.lower()):
        word = word.strip(".-")
        if word:
            tokens.append(word)
        if re.fullmatch(r"[\u4e00-\u9fff]+", word):
            tokens.extend(word[i : i + 2] for i in range(len(word) - 1))
    return tokens


class LocalKnowledge:
    """从本地 Markdown 笔记构建 BM25 索引并返回带出处的段落。"""

    def __init__(self, directory: Path):
        self.documents = []
        for path in sorted(directory.glob("*.md")):
            lines = path.read_text(encoding="utf-8").splitlines()
            heading, paragraph = path.stem, []
            for number, line in enumerate([*lines, ""], 1):
                if line.strip() and not line.startswith("#"):
                    paragraph.append(line.strip())
                    continue
                if paragraph:
                    text = " ".join(paragraph)
                    if not text.startswith("Sources:"):
                        self.documents.append(
                            {
                                "citation": f"knowledge/{path.name}:{number - len(paragraph)}",
                                "heading": heading,
                                "excerpt": text[:1500],
                            }
                        )
                    paragraph = []
                if line.startswith("#"):
                    heading = line.lstrip("# ")
        corpus = [tokenize(doc["excerpt"]) for doc in self.documents]
        self.index = BM25Okapi(corpus) if any(corpus) else None

    def search(self, query: str, limit: int = 4):
        if not self.index or not query.strip():
            return []
        scores = self.index.get_scores(tokenize(query[:400]))
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        return [
            {**self.documents[i], "score": round(float(scores[i]), 3)}
            for i in order
            if scores[i] > 0
        ][: max(0, min(limit, 6))]
