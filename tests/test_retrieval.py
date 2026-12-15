from pathlib import Path

from tracewise.retrieval import LocalKnowledge


def test_knowledge_search_returns_relevant_citations():
    root = Path(__file__).parents[1] / "knowledge"
    knowledge = LocalKnowledge(root)
    results = knowledge.search("ImportError cannot import name distribution version", limit=3)
    assert results
    assert any(x["citation"].startswith("knowledge/python-imports.md:") for x in results)


def test_dependency_search_finds_pip_check_and_reverse_requirements():
    root = Path(__file__).parents[1] / "knowledge"
    results = LocalKnowledge(root).search(
        "pip check installed package reverse dependency constraints", limit=4
    )
    assert results
    assert any("dependencies.md" in x["citation"] for x in results)
