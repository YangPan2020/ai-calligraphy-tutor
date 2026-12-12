"""Validate model output against the evidence sent with this attempt."""
import json

PROMPT_VERSION = "structured-3"
REPORT_FORMAT = """
仅返回 JSON 对象，键为 target_check、strengths、issues、next_exercise、limitations。
target_check 用完整句子写出从图中看到的字形或判断困难的原因。strengths 和 limitations 是字符串数组。issues 至多3条，
每条包含 location、observation、comparison、uncertainty、suggestion（字符串）和
evidence_ids（非空字符串数组）。无参考时 comparison 必须为空字符串。
next_exercise 包含 focus、success_check（字符串）和 steps（非空字符串数组）。success_check 写可从下一张习作照片核对的具体标准。
即使无法可靠判断目标字或临帖质量，也应提供一条具体且可执行的下一轮动作：例如重新框选单字、
对准某个局部拍清后再比较。
"""


def validate_report(content, evidence):
    data = json.loads(content)
    ids = {item["id"] for item in evidence}

    def text(value):
        if not isinstance(value, str):
            return False
        stripped = value.strip().strip("。.!！:：").strip().lower()
        return bool(stripped) and stripped not in {"未完成", "待填写", "待补充", "todo", "n/a"}

    def strings(value):
        return isinstance(value, list) and all(text(item) for item in value)

    if not isinstance(data, dict) or not text(data.get("target_check")):
        raise ValueError("缺少目标字核对")
    if not all(strings(data.get(key)) for key in ("strengths", "limitations")):
        raise ValueError("优点或局限字段无效")
    exercise = data.get("next_exercise")
    if not isinstance(exercise, dict) or not all(text(exercise.get(k)) for k in ("focus", "success_check")):
        raise ValueError("缺少复练重点或验收方法")
    if exercise["focus"].strip() in ids:
        raise ValueError("复练重点须写明具体笔画或部位")
    if not strings(exercise.get("steps")) or not exercise["steps"]:
        raise ValueError("缺少复练步骤")
    issues = data.get("issues")
    if not isinstance(issues, list) or len(issues) > 3:
        raise ValueError("问题列表无效")
    for issue in issues:
        if not isinstance(issue, dict) or not all(text(issue.get(k)) for k in (
            "location", "observation", "uncertainty", "suggestion"
        )):
            raise ValueError("问题缺少位置、观察、限制或改写方法")
        links = issue.get("evidence_ids")
        if not strings(links) or not links or not set(links) <= ids:
            raise ValueError("问题引用了不存在的证据")
        comparison = issue.get("comparison")
        if not isinstance(comparison, str) or (comparison.strip() and not {"R", "O"} & set(links)):
            raise ValueError("对比结论缺少参考证据")
    if not ids.intersection({"R", "O"}):
        advice = [exercise["focus"], exercise["success_check"], *exercise["steps"]]
        advice.extend(issue[key] for issue in issues for key in ("observation", "suggestion"))
        reference_words = ("原帖", "参考图", "范本", "帖本", "颜勤礼碑", "竹山堂连句", "自书告身帖", "标准")
        if any(word in item for item in advice for word in reference_words):
            raise ValueError("无参考模式只能依据习作自身给出观察及复练建议")
    return data


def report_schema(evidence):
    string = {"type": "string"}
    nonempty = {"type": "string", "minLength": 1}
    texts = {"type": "array", "items": nonempty}

    def obj(properties):
        return {"type": "object", "properties": properties,
                "required": list(properties), "additionalProperties": False}

    issue = obj({
        "location": nonempty, "observation": nonempty, "comparison": string,
        "uncertainty": nonempty, "suggestion": nonempty,
        "evidence_ids": {"type": "array", "minItems": 1,
                         "items": {"type": "string", "enum": [item["id"] for item in evidence]}},
    })
    return obj({
        "target_check": nonempty,
        "strengths": texts,
        "issues": {"type": "array", "maxItems": 3, "items": issue},
        "next_exercise": obj({"focus": nonempty, "success_check": nonempty,
                              "steps": {**texts, "minItems": 1}}),
        "limitations": texts,
    })
