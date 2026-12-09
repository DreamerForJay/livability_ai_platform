"""Check LLM answers against the data (F-02 acceptance). Calls the real LLM configured in .env.

    python scripts/eval_llm_answers.py                 # every model in LLM_MODELS
    python scripts/eval_llm_answers.py --model haiku   # one model

For each question and model it prints the answer and two automatic checks:
- districts: every district named in the answer belongs to the asked county;
- numbers: every number with a decimal point, or followed by 分, appears in the data sent to the model.
Flagged answers still need a human look (e.g. a correct number paired with the wrong district).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


# (county, question, expectation). The expectation is (column, ascending): the district with the
# highest (or lowest) value must be named first among that county's districts; "no_rent" means the
# answer must say the data has no rent information.
QUESTIONS = [
    ("台中市", "哪區空氣最好？", ("air_quality_score", False)),
    ("台中市", "哪裡交通最方便？", ("transport_score", False)),
    ("台中市", "哪區風險最低？", ("risk_score", True)),
    ("台中市", "哪裡最適合學生租屋？", None),
    ("台中市", "推薦適合家庭居住的區域", None),
    ("台中市", "我想開一間小咖啡店，哪區比較適合？", None),
    ("台中市", "西屯區和北屯區哪個比較適合通勤族？", None),
    ("台中市", "哪區生活機能最差？", ("facility_score", True)),
    ("台中市", "哪區租金最便宜？", "no_rent"),
    ("台中市", "退休後想住空氣好又安全的地方，推薦哪裡？", None),
    ("台北市", "哪區最適合有小孩的家庭？", None),
    ("高雄市", "哪區交通最不方便？", ("transport_score", True)),
]
NUMBER = re.compile(r"(\d+\.\d+|\d+(?=\s*分))")


def first_named(answer: str, county: str, ranked) -> str | None:
    positions = {}
    for name in ranked["region_name"]:
        short = name.removeprefix(county)
        index = answer.find(short)
        if index >= 0:
            positions[name] = index
    return min(positions, key=positions.get) if positions else None


def check(answer: str, county: str, ranked, all_regions, expect=None) -> list[str]:
    problems = []
    if isinstance(expect, tuple):
        column, ascending = expect
        expected = ranked.sort_values(column, ascending=ascending).iloc[0]["region_name"]
        if first_named(answer, county, ranked) != expected:
            problems.append(f"expected {expected} first")
    elif expect == "no_rent" and not any(word in answer for word in ("沒有", "未包含", "不包含", "未提供", "無")):
        problems.append("does not say rent is missing from the data")
    for name, region_county in zip(all_regions["region_name"], all_regions["county"]):
        short = name.removeprefix(region_county)
        if region_county != county and short in answer and not any(short in own for own in ranked["region_name"]):
            problems.append(f"names {name} from another county")
    values = set()
    for column in ["livability_score", "air_quality_score", "facility_score", "transport_score",
                   "public_service_score", "risk_score"]:
        values |= {round(float(v), 2) for v in ranked[column]}
    for number in NUMBER.findall(answer):
        if round(float(number), 2) not in values:
            problems.append(f"number {number} not in the data")
    return problems


def main() -> int:
    load_env()
    from src import llm
    from src.data_loader import load_all_regions
    from src.services import load_ranked_regions

    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="display name or model id from LLM_MODELS")
    args = parser.parse_args()
    models = llm.available_models()
    if args.model:
        models = [m for m in models if args.model in (m.label, m.model)]
    if not models:
        print("No LLM configured (LLM_BASE_URL, LLM_API_KEY, LLM_MODELS).")
        return 1

    all_regions = load_all_regions()
    jobs = [(model, county, question, expect) for model in models for county, question, expect in QUESTIONS]

    def run(job):
        model, county, question, expect = job
        ranked = load_ranked_regions(None, county)
        try:
            text = llm.ask(question, ranked, model.model)
        except llm.LLMError as exc:
            return job, f"ERROR {exc}", ["call failed"]
        return job, text, check(text, county, ranked, all_regions, expect)

    failed = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for (model, county, question, _), text, problems in pool.map(run, jobs):
            failed += bool(problems)
            status = "OK " if not problems else "CHECK"
            print(f"[{status}] {model.label} | {county} | {question}")
            print("    " + text.replace("\n", "\n    "))
            for problem in problems:
                print(f"    !! {problem}")
    print(f"\n{len(jobs) - failed}/{len(jobs)} answers passed the automatic checks.")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
