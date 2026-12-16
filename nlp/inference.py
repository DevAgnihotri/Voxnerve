"""Step 12 - ONE entry point for all NLP:  analyze("text")  or  analyze(["text 1", "text 2"]).

    from nlp.inference import analyze
    result = analyze("Mera internet teesri baar band hua. Refund chahiye. C1042")
    result["intent"], result["urgency"], result["entities"]["customer_id"]

What happens inside (all on CPU, no internet needed):
  1. intent model (DistilBERT you trained)    -> intent + confidence
  2. sentiment model (DistilBERT you trained) -> sentiment + confidence
  3. confidence rule                          -> if the intent model is unsure, intent becomes general_inquiry + low_confidence=True
  4. entity extractor (regex + Aho-Corasick)  -> customer id, city, plan, amount, dates ...
  5. urgency rule engine                      -> high / medium / low + the reasons
Models are loaded ONCE (singleton) and lists are classified in batches, which is much faster than one by one.
"""
from __future__ import annotations

import time
from pathlib import Path

from nlp.ner import EntityExtractor
from nlp.urgency import UrgencyEngine
from settings import Settings, get_settings

_ENGINE: "NLPEngine | None" = None


class ModelsMissing(RuntimeError):
    pass


def _label_name(label: str, names: list[str]) -> str:
    """Some models store labels as LABEL_0, LABEL_1 ... turn those back into real names."""
    return names[int(label.split("_")[1])] if label.upper().startswith("LABEL_") else label


class NLPEngine:
    def __init__(self, settings: Settings | None = None, intent_clf=None, sentiment_clf=None,
                 intents: list[str] | None = None, sentiments: list[str] | None = None) -> None:
        """intent_clf / sentiment_clf can be passed in (tests do this). Normally they are loaded from nlp/models/."""
        self.s = settings or get_settings()
        import json
        labels = json.loads((Path(__file__).resolve().parent.parent / "labels.json").read_text(encoding="utf-8"))
        self.intents = intents or labels["intents"]
        self.sentiments = sentiments or labels["sentiments"]
        if self.s.nlp_backend == "rules":                    # keyword fallback (nlp/rules_classifier.py), no trained models needed
            from nlp.rules_classifier import RulesPipeline
            intent_clf, sentiment_clf = intent_clf or RulesPipeline("intent"), sentiment_clf or RulesPipeline("sentiment")
        self.intent_clf = intent_clf or self._load("intent_model")
        self.sentiment_clf = sentiment_clf or self._load("sentiment_model")
        self.entities = EntityExtractor(ner_model=self.s.ner_model)
        self.urgency = UrgencyEngine(self.s.urgency_high_score, self.s.urgency_medium_score)

    def _load(self, name: str):
        folder = self.s.models_path() / name
        if not (folder / "config.json").exists():
            raise ModelsMissing(f"{folder} not found. Step 5 is not finished: extract models.zip into nlp/models/ "
                                f"(python -m zipfile -e models.zip nlp/models).")
        from transformers import pipeline          # imported here: heavy, and not needed when models are injected
        return pipeline("text-classification", model=str(folder), device=-1)

    def _classify(self, clf, texts: list[str], names: list[str]) -> list[tuple[str, float]]:
        outs = clf(texts, batch_size=16, truncation=True, max_length=128)       # one batched call for all texts
        return [(_label_name(o["label"], names), float(o["score"])) for o in outs]

    def analyze_many(self, texts: list[str], extra_repeats: list[int] | None = None) -> list[dict]:
        t0 = time.perf_counter()
        intents = self._classify(self.intent_clf, texts, self.intents)
        sents = self._classify(self.sentiment_clf, texts, self.sentiments)
        model_ms = (time.perf_counter() - t0) * 1000 / max(len(texts), 1)
        results = []
        for i, text in enumerate(texts):
            t1 = time.perf_counter()
            raw_intent, conf = intents[i]
            low_conf = conf < self.s.intent_confidence_threshold
            intent = "general_inquiry" if low_conf else raw_intent        # unsure -> safest bucket + tell the Supervisor
            sentiment, sconf = sents[i]
            urg = self.urgency.score(text, intent, sentiment, (extra_repeats or [0] * len(texts))[i])
            results.append({
                "text": text, "intent": intent, "intent_confidence": round(conf, 4), "raw_intent": raw_intent,
                "low_confidence": low_conf, "sentiment": sentiment, "sentiment_confidence": round(sconf, 4),
                "urgency": urg["level"], "urgency_score": urg["score"], "urgency_signals": urg["signals"],
                "repeat_count": urg["repeat_count"], "entities": self.entities.extract(text),
                "duplicate_of": None, "summary": None,                    # filled in Step 13
                "ms": round(model_ms + (time.perf_counter() - t1) * 1000, 1),
            })
        return results


def get_engine() -> NLPEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = NLPEngine()
    return _ENGINE


def analyze(text, extra_repeats=None):
    """analyze("one text") -> one dict.   analyze(["a", "b"]) -> list of dicts (batched)."""
    engine = get_engine()
    if isinstance(text, str):
        return engine.analyze_many([text], [extra_repeats or 0])[0]
    return engine.analyze_many(list(text), extra_repeats)
