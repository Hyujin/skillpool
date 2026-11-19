"""Resolve bounded staffing language into strictly validated temporary proposals."""
import json
import re

from pydantic import BaseModel, ConfigDict, Field

from app.modules.ai import service
from app.modules.ai.contracts import Message
from app.modules.manager.recommendation_schemas import Refinement, RefinementSkill


class ProposedRefinement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    required_allocation: int = Field(ge=1, le=100)
    refinement: Refinement | None = None
    reset: bool = False


class Interpretation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation_ids: list[str] = Field(max_length=23)


def wants_refinement(question):
    question = question.casefold()
    if re.search(r"\b(what if|what happens|hypothetical)\b", question):
        return False
    return bool(re.search(r"\b(prioriti[sz]e|prefer|must have|require|reset|reduce|increase|"
                          r"(?:set|change) (?:required )?allocation|show (?:employees|candidates) available|"
                          r"find candidates with|even if)\b", question))


def propose(question, criteria, catalog):
    """Only normalized operations cross the inference boundary. None requests clarification."""
    text = question.casefold().strip().rstrip(".?!")
    if re.fullmatch(r"reset (?:the )?recommendations(?: to (?:the )?(?:original project requirements|baseline))?", text):
        return ProposedRefinement(required_allocation=criteria.required_allocation, reset=True), {}
    if re.search(r"\b(salary|grades?|budget|cost|compensation|ignore|without|remove|drop|exclude|unless|except|or)\b", text):
        return None, {}
    if "even if" in text:
        return None, {}
    allocation = criteria.required_allocation
    refinement = (criteria.refinement or Refinement()).model_copy(deep=True)
    operations = {}
    amounts = re.findall(r"(?<![\d.+-])(\d{1,3})\s*%", text)
    if "%" in text:
        if len(amounts) != 1 or text.count("%") != 1 or not 1 <= int(amounts[0]) <= 100:
            return None, {}
        allocation = int(amounts[0])
        if ("reduce" in text and allocation > criteria.required_allocation
                or "increase" in text and allocation < criteria.required_allocation):
            return None, {}
        operations["allocation"] = {"required_allocation": allocation}
        text = re.sub(r"\d{1,3}\s*%", " ", text)
        text = re.sub(r"\b(?:(?:reduce|increase|set|change) (?:required )?allocation(?: to)?|"
                      r"show (?:employees|candidates) available at|allocation)\b", " ", text).strip()
    if re.search(r"\bfewer (?:scheduling |important.period )?conflicts\b", text):
        operations["conflicts"] = {"fewer_important_period_conflicts": True}
        refinement.fewer_conflicts = True
        text = re.sub(r"\bfewer (?:scheduling |important.period )?conflicts\b", " ", text)
    seniority = re.findall(r"\b(?:prefer|prioriti[sz]e) (junior|mid-level|senior|lead)(?: engineers?| candidates?| employees?)?\b", text)
    if len(seniority) > 1:
        return None, {}
    if seniority:
        refinement.preferred_seniority = seniority[0].title().replace("Mid-Level", "Mid-level")
        operations["seniority"] = {"preferred_seniority": refinement.preferred_seniority}
        text = re.sub(r"\b(?:prefer|prioriti[sz]e) (junior|mid-level|senior|lead)(?: engineers?| candidates?| employees?)?\b", " ", text)
    labels = {}
    for fragment in re.split(r"\b(?:and then|then)\b|,|\band (?=(?:prefer|must have|require)\b)", text):
        fragment = fragment.strip()
        if not fragment or re.fullmatch(r"(?:and|prioriti[sz]e|prefer|with|employees|candidates|having|who|the|a|for|at|to|\s)+", fragment):
            continue
        hard = bool(re.search(r"\b(must have|require)\b", fragment))
        soft = bool(re.search(r"\b(prefer|prioriti[sz]e)\b", fragment))
        if hard == soft:
            return None, {}
        targets = re.findall(r"\b(beginner|intermediate|advanced|expert)\b", fragment)
        if len(set(targets)) > 1:
            return None, {}
        proficiency = targets[0].title() if targets else "Beginner"
        skill_ids = []
        for skill_id, name in sorted(catalog.items(), key=lambda entry: -len(entry[1])):
            pattern = r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)"
            if re.search(pattern, fragment):
                skill_ids.append(int(skill_id))
                labels[str(skill_id)] = name
                fragment = re.sub(pattern, " ", fragment)
        remainder = re.sub(r"\b(must have|require|prefer|prioriti[sz]e|employees?|candidates?|with|stronger|"
                           r"skills?|experience|proficiency|beginner|intermediate|advanced|expert|and|who|have|in|at|the)\b", " ", fragment)
        if not skill_ids or remainder.strip(" .-"):
            return None, {}
        for skill_id in skill_ids:
            operation = f"{'required' if hard else 'preferred'}_{skill_id}"
            if operation in operations or f"{'preferred' if hard else 'required'}_{skill_id}" in operations:
                return None, {}
            skill = RefinementSkill(skill_id=skill_id, proficiency=proficiency)
            group = refinement.required_skills if hard else refinement.preferred_skills
            prior = next((index for index, item in enumerate(group) if item.skill_id == skill_id), None)
            if prior is None:
                group.append(skill)
            else:
                group[prior] = skill
            operations[operation] = {"kind": "required" if hard else "preferred", **skill.model_dump()}
    if not operations or len(refinement.required_skills) > 10 or len(refinement.preferred_skills) > 10:
        return None, {}
    schema = Interpretation.model_json_schema()
    schema["properties"]["operation_ids"]["items"]["enum"] = list(operations)
    messages: list[Message] = [
        {"role": "system", "content": "Interpret these normalized staffing changes. Return each supported operation ID once, or an empty array if unclear. Never add an operation or calculate scores."},
        {"role": "user", "content": json.dumps({"normalized_operations": operations})},
    ]
    selected = service.ai.complete(messages, Interpretation, schema=schema).operation_ids
    if not selected:
        return None, {}
    if len(selected) != len(operations) or set(selected) != set(operations):
        raise ValueError("Invalid staffing operation selection")
    # Include existing criteria in the review card, using only authorized catalog labels.
    labels = {str(skill.skill_id): catalog[str(skill.skill_id)] for skill in
              refinement.required_skills + refinement.preferred_skills if str(skill.skill_id) in catalog}
    return ProposedRefinement(required_allocation=allocation,
                              refinement=refinement if refinement != Refinement() else None), labels
