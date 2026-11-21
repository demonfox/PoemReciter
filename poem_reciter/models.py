from dataclasses import dataclass, field
from typing import List, Optional


@dataclass(frozen=True)
class Poem:
    """Represents a single poem entry."""
    id: int
    header: str
    text: str
    title: str = ""
    dynasty: Optional[str] = None
    author: str = ""

    @property
    def lines(self) -> List[str]:
        return self.text.split("\n") if self.text else []

    def to_prompt_dict(self) -> dict:
        """Serialize prompt metadata without revealing the poem body."""
        return {
            "id": self.id,
            "header": self.header,
            "title": self.title,
            "dynasty": self.dynasty,
            "author": self.author,
            "line_count": len(self.lines),
        }


@dataclass(frozen=True)
class LineComparison:
    """Comparison result for a single line."""
    line_number: int
    expected: str
    actual: str
    is_correct: bool
    total_chars: int = 0
    matched_chars: int = 0
    correct_chars: int = 0
    wrong_chars: int = 0
    extra_chars: int = 0
    char_diffs: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "line_number": self.line_number,
            "expected": self.expected,
            "actual": self.actual,
            "is_correct": self.is_correct,
            "total_chars": self.total_chars,
            "matched_chars": self.matched_chars,
            "correct_chars": self.correct_chars,
            "wrong_chars": self.wrong_chars,
            "extra_chars": self.extra_chars,
            "char_diffs": self.char_diffs,
        }


@dataclass(frozen=True)
class EvaluationResult:
    """Result of checking a user's poem recitation."""
    poem_id: int
    header: str
    is_correct: bool
    expected_text: str
    submitted_text: str
    line_comparisons: List[LineComparison] = field(default_factory=list)
    total_chars: int = 0
    correct_chars: int = 0
    wrong_chars: int = 0
    extra_chars: int = 0
    accuracy: float = 0.0
    poem_stats: Optional[dict] = None

    def to_dict(self) -> dict:
        data = {
            "poem_id": self.poem_id,
            "header": self.header,
            "is_correct": self.is_correct,
            "expected_text": self.expected_text,
            "submitted_text": self.submitted_text,
            "total_chars": self.total_chars,
            "correct_chars": self.correct_chars,
            "wrong_chars": self.wrong_chars,
            "extra_chars": self.extra_chars,
            "accuracy": round(self.accuracy, 4),
            "line_comparisons": [lc.to_dict() for lc in self.line_comparisons],
        }
        if self.poem_stats is not None:
            data["poem_stats"] = self.poem_stats
        return data


@dataclass(frozen=True)
class PoemHint:
    """Masked hint for a poem with a random subset of characters revealed."""
    poem_id: int
    header: str
    hint_text: str
    hint_lines: List[List[dict]] = field(default_factory=list)
    total_chars: int = 0
    revealed_chars: int = 0
    duration_seconds: int = 5

    def to_dict(self) -> dict:
        return {
            "poem_id": self.poem_id,
            "header": self.header,
            "hint_text": self.hint_text,
            "hint_lines": self.hint_lines,
            "total_chars": self.total_chars,
            "revealed_chars": self.revealed_chars,
            "duration_seconds": self.duration_seconds,
        }


@dataclass(frozen=True)
class LineAnalysis:
    """Line-by-line interpretation and memory anchor for a single verse."""
    line_number: int
    text: str
    meaning: str
    memory_anchor: str

    def to_dict(self) -> dict:
        return {
            "line_number": self.line_number,
            "text": self.text,
            "meaning": self.meaning,
            "memory_anchor": self.memory_anchor,
        }


@dataclass(frozen=True)
class PoemAnalysis:
    """Structured poem-wide arc and line-by-line analysis."""
    poem_id: int
    header: str
    overall_arc: str
    lines: List[LineAnalysis] = field(default_factory=list)
    model_name: str = ""
    updated_at: str = ""
    cached: bool = False

    def to_dict(self) -> dict:
        return {
            "poem_id": self.poem_id,
            "header": self.header,
            "overall_arc": self.overall_arc,
            "lines": [line.to_dict() for line in self.lines],
            "model_name": self.model_name,
            "updated_at": self.updated_at,
            "cached": self.cached,
        }



