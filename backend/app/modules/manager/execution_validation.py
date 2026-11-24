"""Request-local execution boundary for conversational staffing evidence."""
from collections.abc import Callable
from decimal import Decimal
from dataclasses import dataclass, replace
from functools import partial
import re
from typing import Literal
from uuid import UUID


Cohort = Literal["evaluated_pool", "mandatory_skills_met", "unresolved"]
Objective = Literal[
    "overview", "requirements", "capacity", "training", "comparison", "rank",
    "blockers", "eligibility", "claim", "history", "scenario", "role", "refinement",
    "disambiguation", "failed_followup",
]
EvidenceIdentity = tuple[int, str, str]
ComparisonOperator = Literal["eq", "ne", "gt", "ge", "lt", "le"]
COMPLEMENT: dict[ComparisonOperator, ComparisonOperator] = {
    "eq": "ne", "ne": "eq", "gt": "le", "ge": "lt", "lt": "ge", "le": "gt",
}

# Match the requested action and its object, rather than treating a domain
# word in a role name or a quoted result as an instruction.
OUTSIDE_STAFFING = re.compile(
    r"\b(?:(?P<translation>translate|translation (?:of|into|to))|"
    r"(?P<project_action>archive|archiving|(?:delete|erase|purge|discard|remove|cancel|undo)\b[^?!.]*"
    r"\b(?:scenario|comparison|project|recommendations?|staffing results?)|"
    r"(?:print|export|download|send|forward)\b[^?!.]*\b(?:comparison|scenario|staffing results?))|"
    r"(?P<nonstaffing_capacity>(?:internet|network|wi[ -]?fi)\s+(?:bandwidth|speed|capacity)|"
    r"(?:conference|meeting|training) room\b|(?:meeting|appointment) (?:time|invite)|"
    r"(?:what time|when)\b[^?!.]*\b(?:meeting|appointment)))\b", re.I,
)
COMPARISON = re.compile(r"\b(?:compar(?:e|ed|ing)|versus|vs|relative to|between|stack up)\b", re.I)
ORDINAL_REFERENCE = re.compile(
    r"\b(?:(?P<prefix>first|second|third|fourth|fifth) (?:candidate|person|employee|name(?=\s+(?:on|in)\s+(?:that|the)\s+comparison))"
    r"|the (?P<relative>former|latter)|"
    r"(?:candidate|person|employee)(?:\s+(?:listed|shown|ranked|presented|in(?: the)?))?\s+"
    r"(?P<suffix>first|second|third|fourth|fifth)(?: (?:place|position))?"
    r"|(?:candidate|person|employee)\s+(?:(?:number|at position)\s+|(?:(?:labeled|labelled)\s+)?#\s*)"
    r"(?P<numbered>[1-5]|one|two|three|four|five)"
    r"|(?P<runner_up>runner[- ]up))\b",
    re.I,
)
PERCENT_UNIT = r"(?:%|percent\b)"
NUMBER = rf"(?:\d+(?:\.\d+)?\s*{PERCENT_UNIT}|(?:one |a )?half|three quarters|a quarter|one quarter)"
OPERATOR = (r"(?:(?:less|greater) than|under|over) or equal to|at least|at most|no (?:less|more) than|(?:more|less|greater|lower) than|"
            r"no (?:higher|lower|fewer) than|(?:at or )?(?:above|below)|up to|over|under|"
            r"(?:a )?(?:maximum|minimum) of|(?:cannot|can['’]t|must not) exceed|(?:staying )?within|"
            r"different from|not (?:equal to |exactly )?")
THRESHOLD = re.compile(rf"(?P<direction>\b(?:{OPERATOR})|[<>]=?|[≤≥])(?:(?<=\w)\s+|(?<!\w)\s*)(?P<value>{NUMBER})", re.I)
NEGATED_BOUND = re.compile(r"\b(?:not|never|isn['’]t|aren['’]t)(?:\s+be)?\s*$", re.I)
FALSE_VALUES = frozenset({"false", "untrue", "incorrect", "inaccurate", "wrong"})
TRUTH_VALUE = r"(?:true|correct|accurate|false|untrue|incorrect|inaccurate|wrong)"
TRUTH_QUALIFIER = rf"(?P<not>not\s+)?(?P<value>{TRUTH_VALUE})"
PREFIX_PROPOSITION = re.compile(
    rf"\s*(?:is it|would it be)\s+{TRUTH_QUALIFIER}\s+(?:to say\s+)?(?:that\s+)?(?P<body>.+?)[?.!\s]*", re.I,
)
SUFFIX_PROPOSITION = re.compile(
    rf"\s*is\s+(?:(?:the )?(?:statement|claim|assertion) (?:that )?)?"
    rf"(?P<body>.+?)\s+{TRUTH_QUALIFIER}[?.!\s]*", re.I,
)
PROPOSITION_QUALIFIER = re.compile(rf"\b{TRUTH_VALUE}\b", re.I)
UNBOUND_COMPARISON = re.compile(
    rf"(?<!\w)(?:{OPERATOR}|[<>≤≥]=?)\s*(?!{NUMBER})"
    r"(?:\d+(?:\.\d+)?|(?:one|two|three|four|five|six|seven|eight|nine|ten)\b)",
    re.I,
)
TRAILING_COMPARISON = re.compile(
    rf"(?P<value>{NUMBER})\s+(?:or\s+(?P<direction>higher|greater|more|lower|less|fewer)"
    rf"|at\s+(?:the\s+)?(?P<limit>most|least))\b", re.I,
)
ALLOCATION_LIMIT = re.compile(rf"\b(?P<limit>floor|ceiling|cap(?:ped)?|lower bound|upper bound)\s*(?:at|of|to|is|=)\s*(?P<value>{NUMBER})", re.I)
LEADING_LIMIT = re.compile(rf"(?P<value>{NUMBER})\s+(?P<limit>floor|ceiling|cap|lower bound|upper bound|maximum|minimum|at most|at least)\b", re.I)
EXTREME_ALLOCATION = re.compile(
    rf"\b(?P<limit>largest|highest|smallest|lowest)\b(?:\s+[\w-]+){{0,3}}\s+allocation\s+(?:is|of|at)\s+(?P<value>{NUMBER})",
    re.I,
)
PERCENT_RANGE = re.compile(
    rf"(?<![\d.])(?P<lower>\d+(?:\.\d+)?)\s*{PERCENT_UNIT}?\s*(?:[-–—]|\bto\b)\s*"
    rf"(?P<upper>\d+(?:\.\d+)?)\s*{PERCENT_UNIT}", re.I,
)
BETWEEN_PERCENT = re.compile(
    rf"\bbetween\s+(\d+(?:\.\d+)?)\s*{PERCENT_UNIT}?\s+and\s+(\d+(?:\.\d+)?)\s*{PERCENT_UNIT}", re.I,
)
APPROXIMATE_PERCENT = re.compile(rf"\b(?:around|roughly|about|approximately|near|close to)\s+{NUMBER}|[~≈]\s*{NUMBER}", re.I)
UNCERTAIN_COMPARISON = re.compile(r"\b(?:unlikely|likely|probably|possibly)\s+(?:to be\s+)?(?:below|above|less than|more than)\b", re.I)
PERCENTAGE = re.compile(rf"(?<![\d.])(?P<value>[+-]?\d+(?:\.\d+)?)\s*{PERCENT_UNIT}", re.I)
ALLOCATION = re.compile(r"\ballocat\w*\b|\b(?:hypothetical|what if|what happens if)\b|"
                        r"\b(?:if|would|could)\b.*\b(?:commitment|workload|staffing|capacity)\b", re.I)
CAPACITY_TARGET = re.compile(
    r"\b(?:capacity|availab\w*|schedul\w*|allocat\w*|workload|conflicts?|leave|calendar)\b"
    r"|\b(?:time|room|bandwidth)\b[^?!.]*\b(?:spare|staff\w*|project|assignment|workload)\b"
    r"|\b(?:work(?:ing)? (?:window|hours|days)|commit to this role)\b", re.I,
)
CAPACITY_METRIC = re.compile(
    r"\b(?:available capacity|capacity available|how much capacity|minimum capacity|capacity free)\b"
    r"|['’]s capacity\b", re.I,
)
EXACT_CAPACITY_PREDICATE = re.compile(
    rf"(?:\bcapacity\s*(?:is\s+|equals?\s+|=\s*)?(?:exactly\s+|equal to\s+)?{NUMBER}"
    rf"|{NUMBER}\s+(?:available\s+)?capacity)[?.!\s]*$", re.I,
)
INDIVIDUAL_CAPACITY = re.compile(
    r"\b(?:she|he|her|his|him)\b|\b(?:this|that|the|one)\s+(?:candidate|employee|person)\b|"
    r"\b(?:candidate|employee|person)\s+(?:\#|(?:number|labeled|labelled|listed|ranked)\b)"
    r"|\b(?:first|second|third|fourth|fifth)\s+(?:candidate|employee|person|applicant|nominee|name)\b", re.I,
)
WORKFORCE_CAPACITY_COMMAND = re.compile(
    r"\s*(?:what scheduling (?:data is available|conflicts affect eligibility)"
    r"|(?:what about|show(?: me)?|describe|summarize|what is)\s+(?:the\s+)?(?:overall\s+)?"
    r"(?:workforce|pool)\s+(?:availability|capacity|scheduling(?: conflicts)?))[?.!\s]*", re.I,
)
EXACT_ALLOCATION_INPUT = re.compile(
    rf"\b(?:at\s+(?P<leading>{NUMBER})\s+(?:required\s+)?allocation"
    rf"|(?:required\s+)?allocation\s+(?:is|were|was|of|to|at)\s+(?P<trailing>{NUMBER}))", re.I,
)
SCOPE_EXCLUSION = re.compile(
    r"\b(?:except|excluding|(?:please\s+)?exclude|do not include|don['\u2019]t include|omitting)\b", re.I,
)
EVIDENCE_EXCLUSION = re.compile(
    r"\b(?:aside from|besides|apart from|other than|leaving out|minus"
    r"|without\s+(?:considering|counting|including|using|factoring in))\b", re.I,
)
PROFILE_PREDICATE = re.compile(r"^\s*(?:does|did|can|could)\s+[^?!.;]+?\s+know\s+[^?!.;]+", re.I)
EVIDENCE_BASIS = re.compile(r"\b(?:under|using|against)\s+(?P<basis>[^?!.;]+)[?.! ]*$", re.I)
CURRENT_EVIDENCE_BASIS = re.compile(
    r"(?:the\s+)?(?:this\s+|current\s+|saved\s+|selected\s+)?(?:role requirements|staffing criteria|criteria|role)", re.I,
)
RESTRICTED_GROUP = re.compile(
    r"\b(?:apply to|affect|among|for)\s+(?!all\b|every\b|the evaluated\b)"
    r"(?:[\w-]+\s+){1,3}(?:employees|candidates|staff|workers|people)\b"
    r"|\b(?:employees|candidates|staff|workers|people)\s+(?:below|above|under|over|on|except|"
    r"missing|lacking|holding|having|based|reporting|working)\b", re.I,
)
GROUP = r"(?:employees|candidates|staff|workers|people|team members)"
GROUP_PREDICATE = re.compile(
    rf"\b{GROUP}\s+(?:(?:are|were|is)\s+)?"
    r"(?:located|based|work(?:ing)?|assigned|posted|resid\w*|live|employed)\s+(?:in|at|from|outside|by|on)\b", re.I,
)
GROUP_QUESTION = re.compile(rf"\b(?:how many|do any|which)\b[^?!.]*\b{GROUP}\b|\b(?:whole|entire) (?:pool|workforce)\b",
                            re.I)
GROUP_TAIL = re.compile(rf"\b{GROUP}\s+(?P<tail>[^?!.;]+)", re.I)
CENSUS_PREFIX = re.compile(rf"\b(?:how many|do any|which)\s+(?P<modifier>[^?!.]*?)\b{GROUP}\b", re.I)
POOL_MODIFIER = re.compile(r"\b(?:pool|workforce)\s+(?:in|from|with|without|based|located|assigned|working)\b", re.I)
UNBOUND_COHORT = re.compile(
    r"\b(?:eligib\w*|qualif\w*)\s+(?:out of|in|from|based in|working in)\s+"
    r"(?!(?:this|the|that)\s+(?:role|project|(?:staffing\s+)?search|scenario|position)\b)"
    r"|\b(?:affect|impact|among|for|within|from|standpoint of)\s+(?:the\s+)?(?:[\w-]+\s+){1,3}"
    r"(?:shift|office|department|division|region|team|group)\b"
    r"|\b(?:below|above|under|over)\s+(?:junior|mid[- ]level|senior|lead)\b", re.I,
)
UNFILTERED_ELIGIBILITY = re.compile(
    r"(?:are |were |have |would )?(?:eligible|qualif(?:y|ied)|met every mandatory requirement)"
    r"(?:\s+for (?:this|the) (?:role|project|position))?", re.I,
)
GROUP_QUALIFIER = re.compile(
    rf"\b(?:senior|junior|mid[- ]level|remote|onsite|active|inactive|contract|part[- ]time|full[- ]time)"
    rf"\s+{GROUP}\b", re.I,
)
HISTORICAL_GROUP = re.compile(rf"\b{GROUP}\s+from (?:the |that )?(?:earlier|prior|previous) (?:comparison|pair)\b", re.I)
HISTORY_VIEW = re.compile(r"\b(?:show|explain|recap|review|revisit|repeat|return|go back|resume|compare|"
                          r"stack up|remind|pull up|what (?:was|were|did)|how (?:did|was|were))\b", re.I)
HISTORICAL_SCENARIO = re.compile(r"\b(?:earlier|previous|prior) (?:allocation|staffing) scenario\b", re.I)
HISTORY_CHANGE = re.compile(r"\b(?:cancel|undo|delete|discard|edit|revise|rename|overwrite|archive|remove|invalidate)\b", re.I)
SCOPE_ADJUNCT = re.compile(
    r"\b(?:using|counting|considering|including)\s+(?:(?:just|solely|only)\b[^?!.;]+|[^?!.;]+\balone\b)"
    r"|\b(?:with|having)\s+[^?!.;]+\b(?:left out|excluded|removed|ignored|withheld|disregarded|discounted|waived|erased|relaxed|lowered|raised)\b"
    r"|\b(?:restricted|limited|confined)\s+to\s+[^?!.;]+"
    r"|\bout of\s+(?!\d)\w[^?!.;]*"
    r"|\b(?:eligible|qualified)\s+for\s+(?:this|the|that)\s+(?:role|project|position)\s+(?:in|from|at)\s+[^?!.;]+",
    re.I,
)
NEGATED_OPERATION = re.compile(
    r"\b(?:do not|don['’]t|never|avoid)\s+(?:run|simulate|evaluate|model|compare|show|replay|recap)\b", re.I,
)
UNSUPPORTED_WINDOW = re.compile(
    r"\b(?:on|during|over|throughout|for|at)\s+(?:the\s+)?(?:weekends?|weeknights?|public holidays?|non[- ]?working days?)\b"
    r"|\b(?:only (?:on )?(?:weekends?|weeknights?)|(?:weekends?|weeknights?) only)\b"
    r"|\b(?:on|during|for)\s+(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b"
    r"|\b(?:this|next|last)\s+(?:calendar\s+|work\s+)?(?:week|month|quarter)\b", re.I,
)
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DAY = r"\d{1,2}(?:st|nd|rd|th)?"
DATE = (rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?"
        rf"|{MONTH}(?:\s+{DAY})?|{DAY}\s+(?:of\s+)?{MONTH})")
DATE_WINDOW = re.compile(
    rf"\b(?:from|on|in|during|between|after|before|through|until|for|starting|ending|beginning)\s+(?:the\s+)?{DATE}\b", re.I,
)
AS_OF_WINDOW = re.compile(r"\bas of\s+[^?!.;,]+", re.I)
PROJECT_EVENT = r"(?:kickoff|launch|handoff|start|end|release)"
EVENT_WINDOW = re.compile(
    rf"\b(?:on|during|at)\s+(?:the\s+)?(?:project\s+)?{PROJECT_EVENT}(?:\s+(?:date|day))?\b", re.I,
)
OUTSIDE_PROJECT_WINDOW = re.compile(
    r"\b(?:outside|before|after|beyond)\s+(?:the\s+)?(?:project|staffing|assignment)\s+(?:window|period|dates?|start|end)\b"
    r"|\b(?:first|last|second|third)\s+(?:(?:\d+|one|two|three|four|five)\s+)?(?:(?:project|working)\s+)?(?:days?|weeks?)\b", re.I,
)
RELATIVE_WINDOW = re.compile(
    r"\b(?:day|week|fortnight|month|quarter)s?\s+(?:before|after|following|since)\s+(?:the\s+)?(?:project\s+)?"
    rf"{PROJECT_EVENT}\b", re.I,
)
TEMPORAL_ADJUNCT = re.compile(
    r"\b(?:during|throughout|starting|ending|before|after|until|since|over|through|later than|earlier than)"
    r"\s+(?P<window>[^?!.;,]+)", re.I,
)
WINDOW_OPERAND = re.compile(
    r"\b(?:on|in|for|at)\s+(?P<window>[^?!.;,]*\b(?:phase|period|window|shift|workweek|mornings?|"
    r"afternoons?|evenings?|weekdays?|weeks?|rollout)\b[^?!.;,]*|(?:days?|weeks?)\s+\d[^?!.;,]*)", re.I,
)
CAPACITY_TARGET_OPERAND = re.compile(r"\b(?:for|in|on)\s+(?P<target>[^?!.;,]+)", re.I)
WORKFORCE_TARGET = re.compile(r"(?:the\s+)?(?:whole\s+|entire\s+|evaluated\s+)?(?:workforce|pool)", re.I)
CONTEXT_WORKLOAD = re.compile(r"(?:her|his|their)\s+(?:current\s+)?(?:workload|schedule)", re.I)
BOUND_HISTORY_TARGET = re.compile(
    rf"(?:(?:the|that)\s+)?(?:{HISTORICAL_SCENARIO.pattern}|(?:(?:earlier|prior|previous)\s+)?comparison)", re.I,
)
PROJECT_WINDOW = re.compile(
    r"(?:the\s+)?(?:(?:this|the|our)\s+)?(?:whole\s+|entire\s+)?"
    r"(?:project(?:\s+(?:window|period|dates|schedule))?|staffing\s+(?:window|period))", re.I,
)
ALTERNATE_CAPACITY_UNIT = re.compile(r"\b(?:FTEs?|full[- ]time equivalents?|half[- ]time)\b", re.I)
SCENARIO_QUERY = re.compile(r"\b(?:what if|what happens|what would|hypothetical|would|could|qualif\w*|"
                            r"eligib\w*|staff at|simulate|test|model|run|change|impact)\b", re.I)
ROLE_QUERY = re.compile(
    r"\b(?:saved role requirements|qualification checklist|entry bar|role expectations)\b"
    r"|\b(?:what|which)\s+(?:skills?|qualifications?|requirements?)\s+"
    r"(?:(?:does|did)\s+)?(?:this|the)\s+(?:role|position)\s+(?:requires?|needs?)\b", re.I,
)
BLOCKER_QUERY = re.compile(r"\b(?:disqualifiers?|(?:eligibility|workforce) blockers?|mandatory skill gaps?)\b", re.I)
BLOCKER_POPULATION = re.compile(
    r"\b(?:disqualifiers?|(?:eligibility|workforce) blockers?)\s+(?:for|among|across|within)\s+"
    r"(?!(?:this|the)\s+(?:role|project|search|position)\b)[^?!.;]+", re.I,
)
POOL_CENSUS = re.compile(
    rf"\s*(?:(?:(?:how many|which|what)\s+(?:(?:all|the|evaluated)\s+)*{GROUP}\s+|who\s+)"
    rf"(?:(?:are|were|is)\s+)?(?:eligible|qualif(?:y|ied)|"
    rf"(?:meet|met|satisfy|satisfied|clear|cleared)\s+(?:all(?:\s+the)?|every)\s+"
    rf"(?:mandatory\s+)?(?:requirements?|conditions?|criteria))"
    rf"|(?:list|show(?: me)?|name)\s+(?:the\s+)?(?:eligible|qualified)\s+{GROUP})"
    rf"(?:\s+(?:for|in)\s+(?:this|the|that)\s+(?:role|project|position|(?:staffing\s+)?search))?[?.!\s]*", re.I,
)
SELECT_RANK = re.compile(r"^\s*(?:who|which)\b[^?!.]*\b(?:best|top|strongest|closest|highest|most suitable)\b", re.I)
NEGATED_TRAINING = re.compile(r"(?:^|[?!.;,])\s*(?:I(?:\s+am|['\u2019]m)?\s+)?"
                              r"(?:not (?:asking for|interested in)|no)\s+[^?!.]*\btrain\w*\b", re.I)
SUBJECT_CONTINUATION = re.compile(r"(?:(?:and\s+)?what|how) about\s+(?P<subject>[^.?!]+)[?.! ]*", re.I)
HISTORICAL_SUBJECT = re.compile(
    r"(?:the )?(?:former|latter|(?:first|second|earlier|previous) (?:candidate|person))(?: from earlier)?[?.! ]*",
    re.I,
)
PENDING_CHOICE = re.compile(r"(?:the\s+)?(?:option\s+)?(?:\d{1,2}|first|second|third|fourth|fifth)[?.! ]*", re.I)
CAPABILITY_EXPLANATIONS = {
    "translation": "I can explain staffing results, but the analyst doesn't translate messages.",
    "project_action": "I can analyze staffing, but I can't archive projects, delete scenarios, or export results. Use the workspace controls where available.",
    "nonstaffing_capacity": "I can check capacity for this staffing role. Meeting times and network capacity are outside that evidence.",
    "negated_operation": "Which staffing analysis would you like me to run?",
    "unsupported_window": "I can check the project’s staffing window. Which supported staffing period should I use?",
}
CLAUSES = re.compile(r"[?!.;]+(?!\d)|[\r\n]+|(?:,?\s+)and\s+(?=(?:when|what|which|how|where|why)\b)", re.I)
ACTION_CONTINUATION = re.compile(
    r"(?:,?\s+\band|,(?=\s*(?:then|after that|next)\b)|[.!?;])\s+(?:(?:then|after that|next)[, ]+)?(?:please\s+)?"
    r"(?:show|list|give|tell|identify|find|check|explain|calculate|estimate|provide|summarize|draft|prepare|recommend"
    r"|leave out|exclude|omit|ignore|rank|review|evaluate|assess)\b", re.I,
)
CONDITIONAL_EXCEPTION = re.compile(
    r"\b(?:unless|except if|provided that|on condition that|contingent on|conditioned on|when assessed against|once|"
    r"factoring in|based (?:solely|only|exclusively) on)\b[^?!.;]+", re.I,
)
REQUIREMENT_OVERRIDE = re.compile(
    r"\b(?:when|after|once|with|if)\s+[^?!.;,]*\b(?:treat(?:ing|ed)?|reclassif\w*|convert\w*|"
    r"mak(?:e|ing)|chang\w*)\b[^?!.;,]*\b(?:optional|preferences?|preferred|mandatory|required)\b",
    re.I,
)
REQUIREMENT_OPERAND = re.compile(r"\b(?:requirements?|(?:skill|proficiency) targets?|eligibility criteria)\b", re.I)
EVIDENCE_OVERRIDE = re.compile(
    r"\b(?:ignoring|disregarding|discounting|setting aside|taking [^?!.;,]+? into account)\b[^?!.;,]*"
    r"|\bwithout\s+(?:a\s+|the\s+|any\s+)?[^?!.;,]*\b(?:requirements?|assignments?|certifications?|leave|evidence|history)\b"
    r"|\bwith\s+[^?!.;,]+?\s+\w+ed\s+as\s+(?:experience|availability|capacity|a requirement)\b"
    r"|\bwith\s+(?:no|zero|fewer|more)\s+(?:[\w-]+\s+){0,3}(?:assignments?|commitments?|certifications?|shifts?|hours?)\b"
    r"|\bwith\s+[^?!.;,]*\b(?:leave|assignments?|commitments?|certifications?)\s+"
    r"(?:omitted|excluded|removed|ignored|disregarded|waived)\b",
    re.I,
)
EXPLICIT_EVIDENCE_BASIS = re.compile(r"\b(?:on the basis of|based on)\s+(?P<basis>[^?!.;,]+)", re.I)
ANSWER_FORMAT = re.compile(r"(?:\s*[,;—–-]\s*|[?.!]\s+)yes or no[?.!\s]*$", re.I)
UNSUPPORTED_QUANTITY = re.compile(
    r"\b(?:at least|at most|exactly|more than|less than|no fewer than|no more than|a minimum of|a maximum of)\s+"
    r"(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:years?|months?|weeks?|days?|hours?|certifications?|positions?|people)\b", re.I,
)
OTHER_ROLE = re.compile(
    r"\b(?:for|to|in)\s+(?:(?:another|a different|the other|the (?:first|second|third))\s+(?:staffing\s+)?"
    r"(?:role|position)|an?\s+(?:[\w-]+\s+){1,4}(?:role|position))\b", re.I,
)
REQUIREMENTS_TARGET = re.compile(r"\bfor\s+(?P<target>[^?!.;]+)\s*[?.!]*$", re.I)
SELECTED_ROLE_TARGET = re.compile(
    r"(?:this|the|that)\s+(?:current\s+|selected\s+|saved\s+)?(?:staffing\s+|project\s+)?"
    r"(?:role|project|position|search)", re.I,
)
ASSUMPTION = re.compile(r"\b(?:assuming|supposing|presuming|given)(?: that)?\s+(?P<condition>[^,?!.;]+)", re.I)
IF_CONDITION = re.compile(r"\b(?<!what )(?<!happens )(?<!happen )if\s+(?P<condition>[^,?!.;]+)", re.I)
CONTEXT_CONDITION = re.compile(r"(?<!^)\b(?:when|while)\s+(?P<condition>[^,?!.;]+)", re.I)
ADDITIONAL_REQUEST = re.compile(
    r"(?:^|[.!?;]\s*)\s*(?:and\s+)?(?:I\s+(?:also\s+)?(?:need|want|would like)|include)\s+"
    r"(?P<name>[^.!?;]+?)['’]s\b|(?:[.!?;]\s*)(?P<possessor>[\w -]+)['’]s\s+[^.!?;]+\b(?:too|also|as well)\b"
    r"|(?:[.!?;]\s*)(?P<assessed>[\w -]+?)\s+(?:(?:still|also)\s+)?needs?\s+[^.!?;]+\b(?:assessment|review|evaluation)\b"
    r"|(?:[.!?;]\s*)(?:is|would)\s+(?P<option>[\w -]+?)\s+also\s+(?:be\s+)?(?:an?\s+)?(?:option|fit|match)\b"
    r"|(?:[.!?;]\s*)(?P<parallel>[\w -]+?)\s+(?:should|could|must)\s+(?:get|receive|have)\s+(?:the\s+)?same\b",
    re.I,
)
CONTINUED_NAME = r"(?:about|with|and|or|versus|vs\.?|include|also)"
ADDITIONAL_SUBJECT = re.compile(r"\s*(?P<name>[\w'’ -]{1,80}?)\s+(?:too|as well|also)\s*", re.I)
CONTINUED_POSSESSIVE = re.compile(r"\s*(?:and\s+)?(?:what|how) about (?P<name>[\w -]+?)['’]s\b", re.I)
BARE_CONTINUATION = re.compile(r"\s*(?:and|also|what about|how about)\s+(?P<name>[\w -]+)\s*", re.I)
START_SUBJECT = re.compile(r"\b(?:when|how soon)\s+(?:can|could|would|does)\s+(?P<name>[\w -]+?)\s+(?:start|begin|join)\b", re.I)
INDIRECT_SUBJECT = re.compile(
    r"\b(?:whether|if)\s+(?P<name>[\w -]+?)\s+"
    r"(?:meets?|miss(?:es)?|qualif(?:y|ies)|knows?|lacks?|satisf(?:y|ies))\b", re.I,
)
ORDINAL_COMPANION = re.compile(
    rf"{ORDINAL_REFERENCE.pattern}\s+(?:and|or|with)\s+(?P<name>[\w -]+?)"
    r"(?=\s+(?:have|qualify|meet|lack|know|are|can)\b|['’]s\b|\s*$)", re.I,
)
AUTOMATIC_OVERVIEW = re.compile(r"\s*summarize current staffing evidence[?.!\s]*", re.I)
CANDIDATE_PREAMBLE = re.compile(
    r"\s*(?:(?:(?:can|could|would) you )?simplify (?:that|this|the answer)"
    r"|I (?:updated|corrected) (?:her|his|their) [\w -]*skills)\s*", re.I,
)
RANK_COMMAND = re.compile(
    r"\s*(?:(?:who(?:['’]s|\s+(?:is|would be))|which\s+(?:candidate|person|employee)\s+(?:is|would be)"
    r"|(?:(?:can|could|would)\s+you\s+|please\s+)?(?:identify|recommend|show(?:\s+me)?|give\s+me))"
    r"\s+(?:the\s+)?(?:best|strongest|closest|top|highest[- ]ranked|most suitable)"
    r"(?:\s+(?:overall|eligible|suited|candidate|match|fit|option|employee|hire))*"
    r"|who\s+would\s+struggle\s+the\s+least|who\s+has\s+the\s+fewest\s+problems\s+meeting\s+these\s+requirements)"
    r"(?:\s+(?:for|to|with)\s+(?:this|the|that)\s+(?:staffing\s+|project\s+)?(?:role|position|project))?"
    r"(?:\s+and\s+what\s+are\s+the\s+tradeoffs)?[?.!\s]*", re.I,
)
RANK_GUIDANCE = re.compile(
    r"\s*(?:(?:can|could|would)\s+you\s+|please\s+)?"
    r"(?:(?:give|offer|provide)(?:\s+me)?\s+(?:staffing\s+)?guidance"
    r"|explain\s+(?:the\s+)?(?:reasoning|rationale))\s+(?:for|about|based on)\s+"
    r"the\s+(?:top|best|strongest|closest)\s+(?:candidate|match|option)"
    r"(?:\s+for\s+(?:this|the)\s+(?:staffing\s+)?role)?[?.!\s]*", re.I,
)
ALLOCATION_PARAMETER = (
    rf"(?:(?:the\s+)?(?:(?:required|staffing)\s+)?allocation\s+(?:(?:is|were|was|of|to|at)\s+)?"
    rf"|(?:we\s+)?(?:set\s+(?:the\s+)?(?:required\s+)?allocation\s+to|allocate(?:\s+at)?|staff\s+at)\s+)?"
    rf"(?:(?:exactly|precisely)\s+)?{NUMBER}(?:\s+(?:required\s+)?allocation)?"
)
ALLOCATION_CONDITION = re.compile(
    rf"(?:{ALLOCATION_PARAMETER}|(?:she|he|they|we)\s+(?:worked?|staffed)\s+at\s+{NUMBER}"
    rf"\s+(?:required\s+)?allocation)", re.I,
)
SCENARIO_COMMAND = re.compile(
    rf"\s*(?:(?:please\s+)?(?:what\s+if|what\s+(?:would happen|happens)\s+(?:if|at)|hypothetical(?:\s+at)?)"
    rf"|(?:(?:can|could|would)\s+(?:you|we)\s+|please\s+)?(?:test|simulate|model|run)\s+"
    rf"(?:(?:(?:an?|the)\s+)?scenario\s+at\s+|(?:an?|the)\s+)?)\s*{ALLOCATION_PARAMETER}"
    rf"(?:\s+with\s+the\s+current\s+role\s+and\s+full\s+pool)?[?.!\s]*", re.I,
)
SCENARIO_CENSUS = re.compile(
    rf"\s*how many\s+(?:(?:evaluated\s+)?{GROUP}\s+)?(?:would\s+)?(?:qualify|be eligible)"
    rf"\s+at\s+(?:an?\s+)?{ALLOCATION_PARAMETER}[?.!\s]*", re.I,
)
SCENARIO_REPLAY = re.compile(
    rf"\s*(?:(?:can|could|would)\s+you\s+|please\s+)?"
    rf"(?:show(?:\s+me)?|summarize|recap|review|revisit|repeat|resume|go\s+back\s+to|return\s+to|pull\s+up|"
    rf"remind\s+me\s+of|what\s+was)\s+(?:the\s+)?{HISTORICAL_SCENARIO.pattern}"
    rf"(?:\s+again)?(?:\s+for\s+(?:the|that)\s+same\s+(?:staffing\s+)?role)?[?.!\s]*", re.I,
)


@dataclass(frozen=True)
class NumericConstraint:
    operator: ComparisonOperator | Literal["range", "unresolved"]
    values: tuple[Decimal, ...]
    bounds: tuple[tuple[ComparisonOperator, Decimal], ...] = ()
    negated: bool = False
    unit: Literal["percent"] = "percent"

    @property
    def exact(self):
        if not self.negated and self.operator == "eq" and 1 <= self.values[0] <= 100 and self.values[0] == int(self.values[0]):
            return int(self.values[0])


@dataclass(frozen=True)
class CoverageGap:
    component: Literal["cohort", "operation", "window", "quantity", "role", "requirements", "evidence"]
    expression: str
    disposition: Literal["unresolved", "unsupported"]


@dataclass(frozen=True)
class ProjectionBasis:
    """Operands of the current renderers, including unsupported substitutions."""

    requirements: Literal["saved"] | CoverageGap = "saved"
    window: Literal["project"] | CoverageGap = "project"
    evidence: Literal["recorded"] | CoverageGap = "recorded"


@dataclass(frozen=True)
class Question:
    text: str
    objectives: frozenset[Objective]
    cohort: Cohort
    explicit_cohort: bool
    ordinals: tuple[int, ...]
    numeric: NumericConstraint | None
    allocation_constraint: bool
    outside_capability: str | None
    prefer_rank: bool
    historical_view: bool
    role_query: bool
    historical_scenario: bool
    automatic_overview: bool
    capacity_metric: bool
    capacity_threshold: NumericConstraint | None
    compound_operations: bool
    coverage_gaps: tuple[CoverageGap, ...]
    scenario_command: bool
    scenario_replay: bool
    pool_census: bool
    rank_command: bool
    clause_count: int
    workforce_capacity: bool
    projection: ProjectionBasis


def numeric_value(value: str) -> Decimal:
    value = value.casefold()
    fractions = {"three quarters": 75, "half": 50, "one half": 50, "a half": 50, "a quarter": 25, "one quarter": 25}
    return Decimal(fractions[value]) if value in fractions else Decimal(re.sub(PERCENT_UNIT, "", value).strip())


def numeric_bound(match) -> tuple[ComparisonOperator, Decimal]:
    operator = match["direction"].casefold()
    comparison: ComparisonOperator
    if operator in {"at least", "no less than", "no lower than", "no fewer than", "at or above", ">=", "≥",
                    "minimum of", "a minimum of", "greater than or equal to", "over or equal to"}:
        comparison = "ge"
    elif operator in {"at most", "no more than", "no higher than", "at or below", "up to", "<=", "≤",
                    "maximum of", "a maximum of", "less than or equal to", "cannot exceed", "can't exceed",
                    "can’t exceed", "must not exceed", "within", "staying within", "under or equal to"}:
        comparison = "le"
    elif operator in {"more than", "greater than", "above", "over", ">"}:
        comparison = "gt"
    elif operator == "different from" or operator.startswith("not"):
        comparison = "ne"
    else:
        comparison = "lt"
    if NEGATED_BOUND.search(match.string[:match.start()]):
        comparison = COMPLEMENT[comparison]
    return comparison, numeric_value(match["value"])


def proposition_wrapper(question):
    return PREFIX_PROPOSITION.fullmatch(question) or SUFFIX_PROPOSITION.fullmatch(question)


def apply_proposition_polarity(inner, wrapper):
    if inner is None or wrapper is None:
        return inner
    negated = (wrapper["value"].casefold() in FALSE_VALUES) != bool(wrapper["not"])
    return replace(inner, negated=inner.negated != negated)


def numeric_constraint(question):
    if wrapper := proposition_wrapper(question):
        return apply_proposition_polarity(numeric_constraint(wrapper["body"]), wrapper)
    if PROPOSITION_QUALIFIER.search(question) and PERCENTAGE.search(question):
        return NumericConstraint("unresolved", tuple(Decimal(match["value"]) for match in PERCENTAGE.finditer(question)))
    if UNCERTAIN_COMPARISON.search(question) and PERCENTAGE.search(question):
        return NumericConstraint("unresolved", tuple(Decimal(match["value"]) for match in PERCENTAGE.finditer(question)))
    if bounds := BETWEEN_PERCENT.search(question):
        return NumericConstraint("range", tuple(Decimal(value) for value in bounds.groups()))
    if bounds := PERCENT_RANGE.search(question):
        return NumericConstraint("range", (Decimal(bounds["lower"]), Decimal(bounds["upper"])))
    quantities = tuple(Decimal(match["value"]) for match in PERCENTAGE.finditer(question))
    bounds = tuple(numeric_bound(match) for match in THRESHOLD.finditer(question)) + tuple(
        ("ge" if match["limit"].casefold() in {"floor", "lower bound", "smallest", "lowest", "minimum", "at least"} else "le",
         numeric_value(match["value"]))
        for pattern in (ALLOCATION_LIMIT, LEADING_LIMIT, EXTREME_ALLOCATION) for match in pattern.finditer(question)
    ) + tuple(
        ("ge" if (match["direction"] or match["limit"]).casefold() in {"higher", "greater", "more", "least"}
         else "le", numeric_value(match["value"]))
        for match in TRAILING_COMPARISON.finditer(question)
    )
    if len(bounds) > 1:
        return NumericConstraint("range", tuple(value for _, value in bounds), bounds)
    if bounds:
        comparison, number = bounds[0]
        if len(quantities) > 1:
            return NumericConstraint("range", quantities, bounds)
        return NumericConstraint(comparison, (number,))
    if len(quantities) > 1:
        return NumericConstraint("range", quantities)
    if quantities:
        if APPROXIMATE_PERCENT.search(question):
            return NumericConstraint("unresolved", quantities)
        return NumericConstraint("eq", quantities)
    if "%" in question:
        return NumericConstraint("unresolved", ())
    return None


def ordinal_positions(question):
    from app.modules.manager.conversation_context import ORDINALS

    positions = ORDINALS | {"former": 1, "latter": 2, "runner-up": 2, "runner up": 2}
    positions.update({word: index for index, word in enumerate(("one", "two", "three", "four", "five"), 1)})
    positions.update({str(index): index for index in range(1, 6)})
    return tuple(dict.fromkeys(
        positions[next(word for word in match.groups() if word).lower()] - 1
        for match in ORDINAL_REFERENCE.finditer(question)
    ))


def named_reference_text(question):
    """Keep ordinal references out of employee-name lookups."""
    return ORDINAL_REFERENCE.sub("they", question)


def analyze_question(question):
    from app.modules.manager.conversation_context import TRAINING, candidate_requirements_requested
    from app.modules.manager.refinements import wants_refinement
    from app.modules.manager.retrieval import DISCOVERY, HALF_ALLOCATION, WHOLE_POOL, requested_cohort

    # A source modifier identifies a previously shown set. It is not a new
    # restriction on the workforce. Other clauses remain in the scope parser.
    scoped_text = HISTORICAL_GROUP.sub("", question)
    scenario_census = bool(SCENARIO_CENSUS.fullmatch(scoped_text))
    cohort = requested_cohort(scoped_text)
    census = GROUP_QUESTION.search(scoped_text) and re.search(r"\b(?:eligible|qualif\w*)\b", scoped_text, re.I)
    unknown_predicate = census and any(
        not UNFILTERED_ELIGIBILITY.fullmatch(match["tail"].strip())
        for match in GROUP_TAIL.finditer(scoped_text)
    )
    unknown_modifier = census and any(
        set(match["modifier"].casefold().split()) - {"the", "all", "evaluated", "eligible", "qualified"}
        for match in CENSUS_PREFIX.finditer(scoped_text)
    )
    scope_adjunct = SCOPE_ADJUNCT.search(scoped_text)
    if (SCOPE_EXCLUSION.search(scoped_text) or GROUP_PREDICATE.search(scoped_text)
            or GROUP_QUALIFIER.search(scoped_text) or POOL_MODIFIER.search(scoped_text)
            or UNBOUND_COHORT.search(scoped_text) or scope_adjunct or unknown_modifier
            or (cohort == "evaluated_pool" and not WHOLE_POOL.search(scoped_text)
                and BLOCKER_POPULATION.search(scoped_text))
            or (cohort == "evaluated_pool" and unknown_predicate and not scenario_census)
            or (cohort == "evaluated_pool" and RESTRICTED_GROUP.search(scoped_text))):
        cohort = "unresolved"
    boundary = OUTSIDE_STAFFING.search(question)
    historical_scenario = HISTORICAL_SCENARIO.search(question)
    operation_text = HISTORICAL_SCENARIO.sub("that result", ANSWER_FORMAT.sub("", question))
    numbers = numeric_constraint(operation_text)
    capacity_metric = bool(CAPACITY_METRIC.search(operation_text))
    capacity_threshold = None
    if (capacity_metric and numbers and numbers.operator == "range"
            and not re.search(r"\b(?:or|unless|except)\b", operation_text, re.I)):
        allocation_input = tuple(EXACT_ALLOCATION_INPUT.finditer(operation_text))
        if len(allocation_input) == 1:
            match = allocation_input[0]
            remaining = operation_text[:match.start()] + " " + operation_text[match.end():]
            threshold = numeric_constraint(remaining)
            if threshold and (threshold.operator in {"gt", "ge", "lt", "le", "ne"}
                              or threshold.operator == "eq" and re.search(r"\bexactly\b", remaining, re.I)):
                numbers = NumericConstraint("eq", (numeric_value(match["leading"] or match["trailing"]),))
                capacity_threshold = threshold
    if HALF_ALLOCATION.fullmatch(question.strip()):
        numbers = NumericConstraint("eq", (Decimal(50),))
    allocation = bool(ALLOCATION.search(operation_text) or HALF_ALLOCATION.fullmatch(question.strip()))
    if numbers and numbers.operator != "eq" and not re.search(r"\b(?:commitment|workload)\b", operation_text, re.I):
        # Bounds on available capacity are a question about evidence. Bounds
        # on required allocation are constraints on a hypothetical search.
        allocation = bool(re.search(r"\ballocat\w*\b", operation_text, re.I))
    predicate_text = wrapper["body"] if (wrapper := proposition_wrapper(operation_text)) else operation_text
    if (capacity_metric and not allocation and numbers and numbers.operator == "eq"
            and not (EXACT_CAPACITY_PREDICATE.search(predicate_text) or THRESHOLD.search(predicate_text))):
        numbers = NumericConstraint("unresolved", numbers.values)
    ordinals = ordinal_positions(question)
    rank_command = bool(RANK_COMMAND.fullmatch(scoped_text) or RANK_GUIDANCE.fullmatch(scoped_text))
    first_clause = CLAUSES.split(scoped_text, maxsplit=1)[0]
    prefer_rank = rank_command or bool(RANK_COMMAND.fullmatch(first_clause)) or bool(SELECT_RANK.search(question))
    role_query = bool(ROLE_QUERY.search(question))
    discovery = DISCOVERY.fullmatch(question.strip())
    clauses = tuple(filter(str.strip, CLAUSES.split(NEGATED_TRAINING.sub("", operation_text))))
    actionable_clauses = sum(bool(
        CAPACITY_TARGET.search(clause) or START_SUBJECT.search(clause) or TRAINING.search(clause)
        or candidate_requirements_requested(clause) or INDIRECT_SUBJECT.search(clause)
    ) for clause in clauses)
    objectives = frozenset(kind for kind, supported in (
        ("rank", prefer_rank),
        ("role", role_query),
        ("scenario", allocation and (SCENARIO_QUERY.search(operation_text) or numbers and capacity_metric) and not role_query),
        ("requirements", candidate_requirements_requested(operation_text)
         or (discovery and not (discovery["train"] or discovery["readiness"]))),
        ("capacity", CAPACITY_TARGET.search(operation_text)),
        ("training", TRAINING.search(NEGATED_TRAINING.sub("", question))
         or (discovery and (discovery["train"] or discovery["readiness"]))),
        ("comparison", COMPARISON.search(question) or re.search(r"\bcomparison\b", question, re.I)),
        ("refinement", wants_refinement(question)),
        ("blockers", BLOCKER_QUERY.search(question)),
    ) if supported)
    outside = boundary.lastgroup if boundary else None
    window = (UNSUPPORTED_WINDOW.search(operation_text) or DATE_WINDOW.search(operation_text)
              or AS_OF_WINDOW.search(operation_text) or EVENT_WINDOW.search(operation_text)
              or OUTSIDE_PROJECT_WINDOW.search(operation_text) or RELATIVE_WINDOW.search(operation_text))
    if not window and CAPACITY_TARGET.search(operation_text):
        window = next((match for pattern in (TEMPORAL_ADJUNCT, WINDOW_OPERAND) for match in pattern.finditer(operation_text)
                       if not THRESHOLD.match(operation_text, match.start())
                       and not PROJECT_WINDOW.fullmatch(match["window"].strip())), None)
    requirement_override = REQUIREMENT_OVERRIDE.search(operation_text)
    evidence_override = EVIDENCE_OVERRIDE.search(operation_text)
    if evidence_override and REQUIREMENT_OPERAND.search(evidence_override.group()):
        requirement_override = requirement_override or evidence_override
        evidence_override = None
    if not evidence_override and objectives.intersection({"requirements", "capacity", "training"}):
        evidence_override = next((match for match in EXPLICIT_EVIDENCE_BASIS.finditer(operation_text)
                                  if not CURRENT_EVIDENCE_BASIS.fullmatch(match["basis"].strip())), None)
    projection = ProjectionBasis(
        requirements=CoverageGap("requirements", requirement_override.group(), "unsupported") if requirement_override else "saved",
        window=CoverageGap("window", window.group(), "unsupported") if window else "project",
        evidence=CoverageGap("evidence", evidence_override.group(), "unsupported") if evidence_override else "recorded",
    )
    if NEGATED_OPERATION.search(operation_text):
        outside = "negated_operation"
    elif window:
        outside = "unsupported_window"
    elif historical_scenario and HISTORY_CHANGE.search(operation_text) and "scenario" not in objectives:
        outside = "project_action"
    continuation = ACTION_CONTINUATION.search(operation_text)
    gaps = []
    if scope_adjunct:
        gaps.append(CoverageGap("cohort", scope_adjunct.group(), "unsupported"))
    if continuation:
        gaps.append(CoverageGap("operation", operation_text[continuation.start():].strip(), "unresolved"))
    if quantity := (UNSUPPORTED_QUANTITY.search(operation_text)
                    or (CAPACITY_TARGET.search(operation_text) and UNBOUND_COMPARISON.search(operation_text))
                    or (capacity_metric and ALTERNATE_CAPACITY_UNIT.search(operation_text))):
        gaps.append(CoverageGap("quantity", quantity.group(), "unsupported"))
    if role := OTHER_ROLE.search(named_reference_text(operation_text)):
        gaps.append(CoverageGap("role", role.group(), "unresolved"))
    elif not role_query and not allocation and not BLOCKER_QUERY.search(operation_text) and candidate_requirements_requested(operation_text):
        if target := REQUIREMENTS_TARGET.search(NEGATED_TRAINING.sub("", operation_text)):
            if not SELECTED_ROLE_TARGET.fullmatch(target["target"].strip()):
                gaps.append(CoverageGap("role", target.group(), "unresolved"))
    if exception := CONDITIONAL_EXCEPTION.search(operation_text):
        gaps.append(CoverageGap("operation", exception.group(), "unresolved"))
    for assumption in ASSUMPTION.finditer(operation_text):
        condition = assumption["condition"].strip()
        if not (EXACT_ALLOCATION_INPUT.fullmatch(condition) or SELECTED_ROLE_TARGET.fullmatch(condition)
                or CURRENT_EVIDENCE_BASIS.fullmatch(condition)):
            gaps.append(CoverageGap("operation", assumption.group(), "unresolved"))
    # Discovery's complete readiness form uses an if-clause to state the training goal.
    if not (discovery and discovery["readiness"]):
        for condition in (match for pattern in (IF_CONDITION, CONTEXT_CONDITION)
                          for match in pattern.finditer(operation_text.strip())):
            if not (ALLOCATION_CONDITION.fullmatch(condition["condition"].strip())
                    or allocation and numbers and numbers.operator != "eq"):
                gaps.append(CoverageGap("operation", condition.group(), "unresolved"))
    scenario_replay = bool(SCENARIO_REPLAY.fullmatch(question))
    return Question(
        text=question, objectives=objectives, cohort=cohort,
        explicit_cohort=cohort != "evaluated_pool" or bool(WHOLE_POOL.search(scoped_text)),
        ordinals=ordinals, numeric=numbers, allocation_constraint=allocation, outside_capability=outside,
        prefer_rank=prefer_rank, historical_view=scenario_replay or bool(HISTORY_VIEW.search(question)), role_query=role_query,
        historical_scenario=bool(historical_scenario), automatic_overview=bool(AUTOMATIC_OVERVIEW.fullmatch(question)),
        capacity_metric=capacity_metric, capacity_threshold=capacity_threshold,
        compound_operations=actionable_clauses > 1,
        coverage_gaps=tuple(gaps),
        scenario_command=scenario_census or bool(SCENARIO_COMMAND.fullmatch(question)),
        scenario_replay=scenario_replay,
        pool_census=bool(POOL_CENSUS.fullmatch(scoped_text)),
        rank_command=rank_command,
        clause_count=sum(not CANDIDATE_PREAMBLE.fullmatch(clause) for clause in clauses),
        workforce_capacity=bool(WORKFORCE_CAPACITY_COMMAND.fullmatch(scoped_text)),
        projection=projection,
    )


@dataclass(frozen=True)
class CandidateCoverage:
    operations: frozenset[Objective] = frozenset()
    allocations: tuple[Decimal, ...] = ()
    capacity_predicate: NumericConstraint | None = None

    @property
    def exact_allocation(self):
        if len(self.allocations) == 1:
            return NumericConstraint("eq", self.allocations).exact


@dataclass(frozen=True)
class RequestIntent:
    question: str
    subject_ids: tuple[int, ...]
    unresolved_subject: bool
    cohort: Cohort
    comparison: bool
    threshold: NumericConstraint | None
    ordered_pair: tuple[int, ...] | None
    allocation: int | None
    required_allocation: int
    evidence_identity: EvidenceIdentity
    authorized_subject_ids: frozenset[int]
    source_message_id: UUID | None = None
    outside_capability: str | None = None
    prior_capacity: bool = False
    history_selected: bool = False
    compatible_objectives: frozenset[Objective] = frozenset()
    unresolved_threshold: bool = False
    explicit_cohort: bool = False
    original: Question | None = None
    subject_scope: Literal["candidate", "comparison", "workforce", "unspecified"] = "unspecified"
    bound_subject_ids: tuple[int, ...] = ()
    required_source: bool = False
    pending_objective: Objective | None = None
    covered_lookups: frozenset[str] = frozenset()
    projection: ProjectionBasis = ProjectionBasis()
    candidate_coverage: CandidateCoverage = CandidateCoverage()
    covered_comparison: bool = False


@dataclass(frozen=True)
class ExecutionPlan:
    objective: Objective
    topic: str
    evidence_identity: EvidenceIdentity
    render: Callable
    required_allocation: int
    subjects: tuple[int, ...] = ()
    cohort: Cohort | None = None
    allocation: int | None = None
    source_message_id: UUID | None = None
    lookup: str | None = None
    projection: ProjectionBasis = ProjectionBasis()

    def map(self, transform):
        return replace(self, render=lambda: transform(self.render()))


@dataclass(frozen=True)
class ValidatedExecution:
    plan: ExecutionPlan
    request: RequestIntent


def identity(result):
    return result.project_version, result.criteria_fingerprint, result.workforce_fingerprint


def plan(objective, topic, result, renderer, *args, subjects=(), cohort=None, lookup=None, **kwargs):
    return ExecutionPlan(objective, topic, identity(result), partial(renderer, *args, **kwargs),
                         result.required_allocation, subjects, cohort, lookup=lookup)


# Complete candidate commands use the same approach as typed lookups. The
# subject slot is normalized only after the existing authorization-aware binder
# has resolved it. Arbitrary suffixes cannot inherit the renderer's defaults.
_CANDIDATE = r"<candidate>"
_CANDIDATE_ROLE = rf"(?:{SELECTED_ROLE_TARGET.pattern}|{PROJECT_WINDOW.pattern})"
_CANDIDATE_HISTORY = (
    r"(?:from earlier|(?:in|on) (?:that|the) comparison|"
    r"in the (?:earlier|prior|previous) (?:allocation|staffing) scenario)"
)
_CANDIDATE_TARGET = rf"(?:the )?{_CANDIDATE}(?: {_CANDIDATE_HISTORY})?"
_CANDIDATE_SUFFIX = rf"(?: (?:for|in|on|over|during|throughout) {_CANDIDATE_ROLE})?"
_POLITE = r"(?:(?:please|(?:could|can|would) you (?:tell me|show me|estimate|check)) )?"
_METRIC = r"(?:(?:minimum|calculated|available|current|staffing) )*(?:availability|capacity|schedule)"
_ALLOCATION_VALUE = rf"[+-]?\d+(?:\.\d+)?\s*{PERCENT_UNIT}(?: (?:staffing )?allocation| commitment)?"
_BOUND = (
    rf"(?:(?:(?:would |is )?(?:not )?(?:be )?)"
    rf"(?:(?:{OPERATOR}|[<>]=?|[\u2264\u2265])\s*|(?:exactly|equal to) )?{NUMBER}"
    r"(?: (?:or (?:more|greater|higher|less|lower|fewer)|at (?:the )?(?:most|least)))?)"
)
_CAPACITY_SHAPE = re.compile(
    rf"(?:at (?P<allocation_projected>{_ALLOCATION_VALUE}), )?(?:for {_CANDIDATE_TARGET}, )?"
    rf"(?:(?:what(?: is|['\u2019]s)|show(?: me)?|tell me|check)|"
    rf"(?:can|could|would) you (?:tell me(?: what is)?|show(?: me)?|check)) (?:the )?"
    rf"(?:{_CANDIDATE_TARGET}['\u2019]s {_METRIC}|{_METRIC} (?:of|for) {_CANDIDATE_TARGET})"
    rf"(?: as {_CANDIDATE_TARGET})?{_CANDIDATE_SUFFIX}"
    rf"|{_POLITE}how much (?:(?:available|staffing) )?capacity "
    rf"(?:(?:does|can) {_CANDIDATE_TARGET} (?:have|commit)|is available to {_CANDIDATE_TARGET}|"
    rf"{_CANDIDATE_TARGET} has){_CANDIDATE_SUFFIX}"
    rf"|(?:{_POLITE}how much room {_CANDIDATE_TARGET} has for {_CANDIDATE_ROLE}"
    rf"|how much of the working window can {_CANDIDATE_TARGET} commit to {_CANDIDATE_ROLE}"
    rf"|is there any room in {_CANDIDATE}['\u2019]s workload"
    rf"|what does {_CANDIDATE}['\u2019]s (?:calendar|schedule) look like{_CANDIDATE_SUFFIX}"
    rf"|(?:what|how) about scheduling)"
    rf"|(?:(?:is|check whether) )?{_CANDIDATE_TARGET}['\u2019]s {_METRIC} (?P<possessive_predicate>{_BOUND}){_CANDIDATE_SUFFIX}"
    rf"|does {_CANDIDATE_TARGET} have (?:enough|(?P<available_predicate>{_BOUND}))(?: of)? "
    rf"(?:{_CANDIDATE}['\u2019]s )?(?:available )?capacity(?: free| available)?{_CANDIDATE_SUFFIX}",
    re.I,
)
_REQUIREMENTS_SHAPE = re.compile(
    rf"(?:(?:and |so )?(?:what|which)(?: skills| requirements| qualification targets| qualifications)? "
    rf"(?:(?:is|are) {_CANDIDATE_TARGET} (?:missing|lacking)|(?:does|would) {_CANDIDATE_TARGET} "
    rf"(?:lack|miss|match(?: and (?:miss|missing))?|have|meet))"
    rf"|(?:and )?what(?: is|['\u2019]s) (?:missing|unmet) with {_CANDIDATE_TARGET}"
    rf"|(?:does|can|could|would) {_CANDIDATE_TARGET} (?:qualify(?: now)?|satisfy the role(?: requirements)?|"
    rf"(?:already )?meet (?:the (?:bar|requirements|targets)|the <skill> target))"
    rf"|(?:why )?(?:wouldn['\u2019]t|would|could|might|may) {_CANDIDATE_TARGET} "
    rf"(?:work out|be a (?:good|poor|weak|strong) (?:fit|match))"
    rf"|(?:(?:can|could|would) you |please )?(?:assess|outline|describe|show(?: me)?) {_CANDIDATE_TARGET}['\u2019]s (?:role )?"
    rf"(?:qualifications|skills|requirements|(?:qualification )?gaps)"
    rf"|(?:can|could|would) you show whether {_CANDIDATE_TARGET} qualifies"
    rf"|(?:can|could|would) you (?:outline|walk me through) (?:which|the) qualifications "
    rf"{_CANDIDATE_TARGET} (?:already satisfies|brings to this role)"
    rf"|what else can you tell me about {_CANDIDATE}['\u2019]s qualifications"
    rf"|what are {_CANDIDATE}['\u2019]s (?:role )?(?:gaps|missing skills|qualifications)"
    rf"|what would change if {_CANDIDATE_TARGET} worked at (?P<allocation_worked_at>{_ALLOCATION_VALUE})"
    rf"|(?:with the same role requirements, )?would (?P<allocation_proposed>{_ALLOCATION_VALUE}) make {_CANDIDATE_TARGET} eligible"
    rf"|would a smaller commitment of (?P<allocation_commitment>{_ALLOCATION_VALUE}) change {_CANDIDATE}['\u2019]s eligibility)"
    rf"(?: (?:at|with) (?:a )?(?P<allocation_requested>{_ALLOCATION_VALUE}))?{_CANDIDATE_SUFFIX}", re.I,
)
_TRAINING_SHAPE = re.compile(
    rf"what(?: skill)? (?:(?:does|will) {_CANDIDATE_TARGET} need to|should {_CANDIDATE_TARGET}) "
    rf"(?:train|learn|improve|practice|develop|upskill)(?: before being eligible| to join| to qualify)?"
    rf"{_CANDIDATE_SUFFIX}", re.I,
)
_CANDIDATE_COMMANDS = {
    "capacity": _CAPACITY_SHAPE, "requirements": _REQUIREMENTS_SHAPE,
    "eligibility": _REQUIREMENTS_SHAPE, "training": _TRAINING_SHAPE,
}
_CANDIDATE_REFERENCE = re.compile(r"\b(?:the|this|that) (?:candidate|employee|person)\b", re.I)
_CANDIDATE_PRESENTATION = re.compile(
    r"(?:can i get a simplified answer|(?:(?:can|could|would) you )?simplify (?:it|that)|"
    r"explain (?:it|that) more simply)", re.I,
)
_CAPACITY_CONDITION = re.compile(rf" if (?:required )?allocation is (?P<conditional>{_ALLOCATION_VALUE})$", re.I)


_COMPARISON_REPLAY = re.compile(
    rf"(?:(?:can|could|would) you |please )?"
    rf"(?:(?:compare|review) (?:those two|the (?:same (?:two|pair)|candidates)|that comparison)(?: again)?"
    rf"|(?:return|go back) to the (?:earlier|previous|prior) (?:comparison|candidate pair)"
    rf"|how do the two candidates from the (?:earlier|previous|prior) comparison stack up"
    rf"|who is the stronger choice(?: and why)?|which one is better|why would you pick one over the other)",
    re.I,
)


def covers_comparison(text, pair, history_selected):
    from app.modules.manager.retrieval import COMPARISON_REASON

    command = text.strip().rstrip("?.! ")
    reason = re.sub(r"^(?:(?:can|could|would) you )?remind me ", "", command, flags=re.I)
    return bool(pair or _COMPARISON_REPLAY.fullmatch(command) or COMPARISON_REASON.fullmatch(reason)
                or history_selected and PENDING_CHOICE.fullmatch(command))


def candidate_request_coverage(text, references, subject_ids, *, pending_reply, history_selected, lookups):
    from app.modules.manager.conversation_context import NAME_REPAIR, PERSON_ANAPHOR
    from app.modules.manager.retrieval import DIRECT_CANDIDATE, DISCOVERY, HALF_ALLOCATION, evaluated_candidate, evaluated_matches

    if len(subject_ids) != 1:
        return CandidateCoverage()
    if "candidate_role_evidence" in lookups:
        lookup = DIRECT_CANDIDATE.fullmatch(text.strip())
        return CandidateCoverage(frozenset({"capacity" if lookup["capacity"] else "requirements"}))
    employee_id, = subject_ids
    if discovery := DISCOVERY.fullmatch(text.strip()):
        operand = next(discovery[key] for key in ("name", "absent", "skills", "train", "readiness", "correction")
                       if discovery[key])
        matches = evaluated_matches(references, operand.strip())
        if matches == [employee_id] or (discovery["correction"] and employee_id in matches):
            operation = "training" if discovery["train"] or discovery["readiness"] else "requirements"
            return CandidateCoverage(frozenset({operation}))
    if HALF_ALLOCATION.fullmatch(text.strip()):
        return CandidateCoverage(frozenset({"requirements"}), (Decimal(50),))
    text = ANSWER_FORMAT.sub("", text).strip().rstrip("?.! ")
    text = re.sub(r"[?!.;,] (?:i (?:am )?not asking for|no) training[?.! ]*$", "", text, flags=re.I)
    text = text.strip().rstrip("?.! ")
    # Unwrap formatting and proposition polarity using the same syntax as
    # numeric interpretation. The predicate body still has to match in full.
    if wrapper := proposition_wrapper(text):
        text = wrapper["body"]
    text = re.sub(r"\s+", " ", text)
    candidate = evaluated_candidate(references, employee_id)
    if candidate is None:
        return CandidateCoverage()
    label = candidate.display_name
    name = re.sub(r"\s*\[demo:v\d+\]$", "", label, flags=re.I)
    aliases = {label, name, *name.split()}
    aliases.update(f"C{index:02d}" for index, row in enumerate(
        (references.candidates + references.near_matches)[:10], 1) if row.employee_id == employee_id)
    aliases = sorted((alias for alias in aliases if evaluated_matches(references, alias) == [employee_id]),
                     key=lambda alias: (-len(alias), alias))
    if aliases:
        text = re.sub(r"(?<!\w)(?:" + "|".join(map(re.escape, aliases)) + r")(?!\w)", _CANDIDATE, text, flags=re.I)
    # A named target is supported only when it is part of the saved role.
    for skill in candidate.matched_skills:
        text = re.sub(r"(?<=meet the )" + re.escape(skill.name) + r"(?= target\b)", "<skill>", text, flags=re.I)
    text = ORDINAL_REFERENCE.sub(_CANDIDATE, text)
    text = _CANDIDATE_REFERENCE.sub(_CANDIDATE, text)
    text = PERSON_ANAPHOR.sub(lambda match: _CANDIDATE + (
        "'s" if match[0].lower() in {"his", "her", "their"} and
        re.match(r"\s+(?:capacity|availability|qualifications|workload|calendar|schedule|eligibility|minimum)", text[match.end():], re.I)
        else ""), text)
    first_clause, separator, remainder = text.partition("? ")
    if separator and _CANDIDATE_PRESENTATION.fullmatch(first_clause):
        text = remainder
    # A report of an already-applied skill update does not change the criteria.
    text = re.sub(r"^i updated <candidate>(?:'s)? [\w+#.-]+ skills?\. (?=does )", "", text, flags=re.I)
    if (_CANDIDATE_PRESENTATION.fullmatch(text)
            or re.fullmatch(r"(?:and )?(?:what|how) about (?:the )?<candidate>|retry", text, re.I)
            or ((pending_reply or history_selected) and PENDING_CHOICE.fullmatch(text))
            or ((pending_reply or NAME_REPAIR.match(text)) and NAME_REPAIR.sub("", text) == _CANDIDATE)
            or re.fullmatch(r"<candidate> bruh", text, re.I)):
        return CandidateCoverage(frozenset(_CANDIDATE_COMMANDS))
    condition = _CAPACITY_CONDITION.search(text)
    capacity_command = text[:condition.start()] if condition else text
    operations = set()
    allocations = set()
    predicate = None
    for operation, command in _CANDIDATE_COMMANDS.items():
        match = command.fullmatch(capacity_command if operation == "capacity" else text)
        if not match:
            continue
        operations.add(operation)
        operands = [value for name, value in match.groupdict().items() if name.startswith("allocation_") and value]
        if operation == "capacity":
            expression = match["possessive_predicate"] or match["available_predicate"]
            if expression:
                predicate = (apply_proposition_polarity(numeric_constraint(expression), wrapper)
                             or NumericConstraint("unresolved", ()))
            if condition:
                operands.append(condition["conditional"])
        allocations.update(Decimal(PERCENTAGE.search(operand)["value"]) for operand in operands)
    return CandidateCoverage(frozenset(operations), tuple(sorted(allocations)), predicate)


def request_intent(question: Question, result, *, previous=None, history=None, reply_id=None,
                   prior_capacity=False, retry_rank=False, pending_repair=False, inherit_scenario=False,
                   rank_requested=False, reference_result=None, role_label=""):
    from app.modules.manager.conversation_context import (
        NAME_REPAIR, CandidateSubject, ComparisonSubject, PERSON_ANAPHOR, SIMPLIFY,
    )
    from app.modules.manager.retrieval import (
        DISCOVERY, HALF_ALLOCATION, PAIR_REQUEST, covered_lookup_commands, evaluated_matches,
        interpreted_candidate_reference, lookup_references, requested_pair,
    )

    text = question.text
    references = reference_result or result
    pair = requested_pair(text, references)
    source = history.source if history and history.source else previous
    source_scope = source.context.base_subject if source else None
    if question.ordinals and history and history.source and isinstance(source_scope, ComparisonSubject):
        comparison = PAIR_REQUEST.fullmatch(text.strip())
        if comparison:
            members = []
            for fragment in comparison.groups():
                positions = ordinal_positions(fragment)
                matches = ([source_scope.employee_ids[positions[0]]]
                           if len(positions) == 1 and positions[0] < len(source_scope.employee_ids)
                           and (ORDINAL_REFERENCE.fullmatch(fragment)
                                or ORDINAL_REFERENCE.fullmatch(re.sub(r"^the\s+", "", fragment, flags=re.I)))
                           else evaluated_matches(references, fragment))
                if len(matches) == 1:
                    members.extend(matches)
            if len(set(members)) == 2:
                pair = tuple(members)
    # Parse each clause independently, then retain all uniquely matched
    # references, including bare continuations and possessive names.
    subjects = list(pair or ())
    ambiguous = pair == ()
    for reference in ADDITIONAL_REQUEST.finditer(text):
        name = reference["name"] or reference["possessor"] or reference["assessed"] or reference["option"] or reference["parallel"]
        matches = evaluated_matches(references, name.strip())
        if len(matches) == 1:
            subjects.extend(matches)
        else:
            ambiguous = True
    rows = [(row.employee_id, row.display_name) for row in result.candidates + result.near_matches]
    names = sorted({re.sub(r"\s*\[demo:v\d+\]$", "", name, flags=re.I).strip()
                    for name in [display for _, display in rows] + [row["display_name"] for row in result._omitted.values()]
                    if name.strip()}, key=lambda name: (-len(name), name))
    clauses = () if question.rank_command or HALF_ALLOCATION.fullmatch(text.strip()) else CLAUSES.split(text)
    for index, clause in enumerate(filter(str.strip, clauses)):
        name_clause = named_reference_text(clause) if history and history.source else clause
        recognized, matches = lookup_references(name_clause, references)
        if not recognized:
            recognized, matches = interpreted_candidate_reference(name_clause, references)
        ids = [row.employee_id for row in matches]
        for extra in (ADDITIONAL_SUBJECT.fullmatch(clause), CONTINUED_POSSESSIVE.match(clause),
                      BARE_CONTINUATION.fullmatch(clause) if index else None, START_SUBJECT.search(clause),
                      INDIRECT_SUBJECT.search(clause),
                      ORDINAL_COMPANION.search(clause)):
            if extra and not (PERSON_ANAPHOR.fullmatch(extra["name"].strip()) or ordinal_positions(extra["name"])):
                extra_ids = evaluated_matches(references, extra["name"].strip())
                if len(extra_ids) != 1:
                    ambiguous = True
                else:
                    ids.extend(extra_ids)
        # A pair or a deliberate identity correction has a dedicated binder.
        # Only unresolved clauses outside those forms prevent execution.
        if recognized and not ids and not pair and not pending_repair:
            ambiguous = True
        if len(set(ids)) > 1 and not pair and not re.search(r"\b(?:and|or|with|versus)\b", clause, re.I):
            ambiguous = True
        subjects.extend(ids)
        residual = clause
        for name in names:
            if not name or pending_repair:
                continue
            residual, full = re.subn(r"(?<!\w)" + re.escape(name) + r"(?!\w)", " ", residual, flags=re.I)
            if full:
                found = evaluated_matches(references, name)
                if len(found) != 1:
                    ambiguous = True
                else:
                    subjects.extend(found)
        for token in {name.split()[0] for name in names if name}:
            if pending_repair:
                break
            if re.search(
                rf"(?:^|\b{CONTINUED_NAME}\s+)(?:also\s+)?{re.escape(token)}"
                rf"(?=\s*(?:['\u2019]s\b|too\b|as well\b|also\b|$))"
                rf"|(?<!\w){re.escape(token)}['\u2019]s\b"
                rf"|\b(?:could|would|can|does|did|is|was)\s+{re.escape(token)}\b", residual.strip(), re.I):
                found = evaluated_matches(references, token)
                if len(found) != 1:
                    ambiguous = True
                else:
                    subjects.extend(found)
    discovery = DISCOVERY.fullmatch(text.strip())
    if discovery and discovery["correction"]:
        subjects = [employee for employee in evaluated_matches(references, discovery["correction"].strip())
                    if not isinstance(source_scope, CandidateSubject) or employee != source_scope.employee_id]
        ambiguous = len(subjects) != 1
    elif discovery and not question.rank_command:
        name = next(discovery[key] for key in ("name", "absent", "skills", "train", "readiness") if discovery[key])
        matches = evaluated_matches(references, name.strip())
        if len(matches) == 1:
            subjects.extend(matches)
        else:
            ambiguous = True
    elif source and isinstance(source_scope, CandidateSubject) and NAME_REPAIR.match(text.strip()):
        name = NAME_REPAIR.sub("", text.strip()).rstrip("?.! ")
        matches = evaluated_matches(references, name)
        if len(matches) == 1:
            subjects.extend(matches)
    bounds = ()
    pending_objective = None
    if question.ordinals:
        if isinstance(source_scope, ComparisonSubject) and history and history.source:
            if all(index < len(source_scope.employee_ids) for index in question.ordinals):
                bounds = tuple(source_scope.employee_ids[index] for index in question.ordinals)
            else:
                ambiguous = True
        elif not pair:
            ambiguous = True
    elif history and history.source and isinstance(source_scope, ComparisonSubject):
        position = history.request.position
        bounds = source_scope.employee_ids if position is None else (source_scope.employee_ids[position],)
    elif source and isinstance(source_scope, CandidateSubject) and not subjects and (
            prior_capacity or source.status == "answered" and (
                (history and history.source) or PERSON_ANAPHOR.search(text)
                or _CANDIDATE_REFERENCE.search(text)
                or SIMPLIFY.search(text)
                or (not question.workforce_capacity and SUBJECT_CONTINUATION.fullmatch(text.strip()))
            )):
        bounds = (source_scope.employee_id,)
    elif pending_repair and source and source.context.pending and source.context.pending.candidate_ids:
        choice = PENDING_CHOICE.fullmatch(text.strip())
        if choice:
            token = re.search(r"\d+|first|second|third|fourth|fifth", choice.group(), re.I).group().lower()
            index = int(token) - 1 if token.isdigit() else ("first", "second", "third", "fourth", "fifth").index(token)
            options = source.context.pending.candidate_ids
            if 0 <= index < len(options):
                bounds = (options[index],)
                pending_objective = {"schedule": "capacity", "training_priorities": "training"}.get(
                    source.context.pending.operation, "requirements",
                )
            else:
                ambiguous = True
    if (not subjects and not bounds and (source_scope is None or isinstance(source_scope, ComparisonSubject))
            and (_CANDIDATE_REFERENCE.search(text) or PERSON_ANAPHOR.search(text))
            and not any(gap.component == "operation" for gap in question.coverage_gaps)):
        ambiguous = True
    scope = "comparison" if len(set(bounds).union(subjects)) > 1 or pair else (
        "candidate" if bounds or subjects or question.ordinals else
        "workforce" if question.explicit_cohort or GROUP_QUESTION.search(text) else "unspecified"
    )
    covered_lookups = covered_lookup_commands(text, role_label)
    coverage = candidate_request_coverage(
        text, references, set(subjects).union(bounds),
        pending_reply=bool(source and source.context.pending),
        history_selected=bool(history and history.source), lookups=covered_lookups,
    )
    planned_allocation = None
    numeric = question.numeric
    if coverage.allocations:
        planned_allocation = coverage.exact_allocation
    elif numeric and question.allocation_constraint and "refinement" not in question.objectives:
        planned_allocation = numeric.exact
    elif source and inherit_scenario and not (numeric and question.allocation_constraint):
        planned_allocation = source.scenario_allocation
    # The snapshot can be baseline or recalculated, but cannot change the
    # number or operator extracted from the question.
    threshold = coverage.capacity_predicate or question.capacity_threshold or (numeric if numeric and not coverage.allocations and not question.allocation_constraint and (
        numeric.operator in {"gt", "ge", "lt", "le", "ne"} or
        numeric.operator == "eq" and question.capacity_metric
    ) else None)
    projection = question.projection
    # A capacity "for" operand can identify the employee, role, or window.
    # Resolve it against the same authorized aliases used by subject binding.
    if (projection.window == "project" and "capacity" in question.objectives and not question.coverage_gaps
            and question.cohort == "evaluated_pool" and "candidate_role_evidence" not in covered_lookups):
        for operand in CAPACITY_TARGET_OPERAND.finditer(named_reference_text(text)):
            target = operand["target"].strip()
            if (PROJECT_WINDOW.fullmatch(target) or SELECTED_ROLE_TARGET.fullmatch(target)
                    or WORKFORCE_TARGET.fullmatch(target) or ALLOCATION_CONDITION.fullmatch(target)
                    or target.casefold() == role_label.casefold()
                    or (bounds and (PERSON_ANAPHOR.fullmatch(re.sub(r"^the\s+", "", target, flags=re.I))
                                    or CONTEXT_WORKLOAD.fullmatch(target)))
                    or (history and history.source and BOUND_HISTORY_TARGET.fullmatch(target))
                    or set(evaluated_matches(references, target)).intersection((*subjects, *bounds))):
                continue
            projection = replace(projection, window=CoverageGap("window", operand.group(), "unresolved"))
            break
    return RequestIntent(
        question=text, subject_ids=tuple(dict.fromkeys(subjects)), unresolved_subject=ambiguous,
        cohort=question.cohort, comparison=bool(COMPARISON.search(text)), ordered_pair=pair, threshold=threshold,
        allocation=planned_allocation, required_allocation=result.required_allocation, evidence_identity=identity(result),
        authorized_subject_ids=frozenset(employee_id for employee_id, _ in rows).union(result._omitted),
        source_message_id=source.message_id if source else reply_id, outside_capability=question.outside_capability,
        prior_capacity=prior_capacity, history_selected=bool(history and history.source),
        compatible_objectives=question.objectives | ({"rank"} if retry_rank or rank_requested else set()),
        unresolved_threshold=bool(
            any(constraint and constraint.operator in {"range", "unresolved"} for constraint in (numeric, threshold))
            or any(value < 0 or value > 100 for constraint in (numeric, threshold)
                   if constraint for value in constraint.values)
        ),
        explicit_cohort=question.explicit_cohort, original=question, subject_scope=scope,
        bound_subject_ids=bounds, required_source=bool(history and history.source), pending_objective=pending_objective,
        covered_lookups=covered_lookups, projection=projection,
        candidate_coverage=coverage,
        covered_comparison=covers_comparison(text, pair, bool(history and history.source)),
    )


def validate_execution(request: RequestIntent, proposed: ExecutionPlan):
    """Return a validated execution or a clarification, before calling any renderer."""
    from app.modules.manager.conversation_context import ContextualAnswer, claim_followup

    def clarify(message, topic="retrieval_clarification"):
        return ContextualAnswer("clarification", message, [], topic)

    if proposed.evidence_identity != request.evidence_identity:
        return clarify("The staffing evidence changed. Refresh recommendations before continuing.")
    if proposed.objective == "overview":
        if request.original and request.original.automatic_overview and not proposed.subjects and proposed.required_allocation == request.required_allocation:
            return ValidatedExecution(proposed, request)
        return clarify("Which staffing question should I answer?")
    if request.outside_capability:
        return clarify(CAPABILITY_EXPLANATIONS[request.outside_capability])
    original = request.original
    gaps = {gap.component for gap in original.coverage_gaps} if original else set()
    if request.projection != proposed.projection:
        if request.projection.requirements != proposed.projection.requirements:
            return clarify("Should I assess this against the saved requirements for this staffing role?")
        if request.projection.window != proposed.projection.window:
            return clarify(CAPABILITY_EXPLANATIONS["unsupported_window"])
        return clarify("Should I use the staffing evidence as recorded, including existing assignments?")
    if "role" in gaps:
        return clarify("Which saved staffing role should I use?")
    if "quantity" in gaps:
        return clarify("Should I check the saved requirements for this staffing role?")
    if request.candidate_coverage.allocations:
        allocation = request.candidate_coverage.exact_allocation
        if allocation is None:
            return clarify("Which exact whole allocation percentage should I evaluate?")
        if proposed.allocation != allocation or proposed.required_allocation != allocation:
            return clarify(f"Should I evaluate this candidate at {allocation}% required allocation?")
    if original and original.numeric and original.allocation_constraint and proposed.objective != "refinement":
        if original.numeric.exact is None:
            return clarify("That allocation is a bound or range. Which exact whole percentage should I evaluate?")
        if "scenario" not in original.objectives:
            return clarify("Are you asking about the saved role, or testing a hypothetical allocation?")
    if (proposed.required_allocation != request.required_allocation
            or (request.allocation is not None and proposed.required_allocation != request.allocation)
            or proposed.allocation != request.allocation or
            ((proposed.source_message_id or request.required_source) and
                proposed.source_message_id != request.source_message_id)):
        return clarify("Which staffing scenario or earlier result should I use?", "historical_reference")
    if proposed.objective == "refinement":
        if gaps:
            return clarify("Which temporary change to the staffing search should I propose?")
        if ("refinement" not in request.compatible_objectives or request.subject_ids or request.unresolved_subject
                or SCOPE_EXCLUSION.search(request.question)):
            return clarify("Which temporary change to the staffing search should I propose?")
        # The existing refinement parser separately validates supported criteria.
        # Preference wording describes a proposal, rather than a cohort to report.
        return ValidatedExecution(proposed, request)
    if (request.cohort == "unresolved" or
            (request.explicit_cohort and proposed.cohort != request.cohort) or
            (proposed.cohort == "mandatory_skills_met" and request.cohort == "evaluated_pool"
             and (proposed.objective != "claim" or request.explicit_cohort))):
        return clarify("I can't isolate that subgroup in the current staffing evidence. Which supported group should I use?")
    if proposed.lookup and proposed.lookup not in request.covered_lookups:
        return clarify("Which saved role, candidate, or supported workforce group should I check?")
    if not request.authorized_subject_ids.issuperset(proposed.subjects):
        return clarify("I couldn't verify a requested employee in this staffing search.", "candidate_requirements")
    if proposed.objective == "disambiguation":
        return ValidatedExecution(proposed, request)
    if request.pending_objective and proposed.objective != request.pending_objective:
        return clarify("What would you like to check about that employee?")
    if request.ordered_pair is not None and (
            proposed.objective != "comparison" or proposed.subjects != request.ordered_pair):
        return clarify("I couldn't verify the requested pair in that order. Which two candidates should I compare?",
                       "historical_reference")
    requested_subjects = set(request.subject_ids) | set(request.bound_subject_ids)
    if request.unresolved_subject or (requested_subjects and requested_subjects != set(proposed.subjects)):
        return clarify("I couldn't verify the complete candidate reference. Which evaluated employees should I use?",
                       "candidate_requirements")
    if proposed.subjects and proposed.objective in {"requirements", "capacity", "training"}:
        if not requested_subjects:
            return clarify("Which evaluated employee should I use?", "candidate_requirements")
        if EVIDENCE_EXCLUSION.search(request.question):
            return clarify("Should I check all the saved requirements and staffing evidence for this employee?")
        if original and original.clause_count > 1:
            return clarify("Which staffing question should I answer first?")
        if proposed.objective in {"requirements", "training"}:
            if PROFILE_PREDICATE.search(request.question):
                return clarify("I can check the employee against the saved role requirements. Is that what you want to verify?")
            if basis := EVIDENCE_BASIS.search(request.question):
                if not (CURRENT_EVIDENCE_BASIS.fullmatch(basis["basis"].strip())
                        or ALLOCATION_CONDITION.fullmatch(basis["basis"].strip())):
                    return clarify("Should I assess this employee against the saved requirements for this staffing role?")
    if original and (original.compound_operations or "operation" in gaps):
        return clarify("Which staffing question should I answer first?")
    if original and proposed.objective == "scenario":
        if request.history_selected:
            if not (original.scenario_replay or PENDING_CHOICE.fullmatch(request.question.strip())):
                return clarify("Which staffing question should I answer about that earlier scenario?", "historical_reference")
        elif not original.scenario_command:
            return clarify("Which single whole allocation should I evaluate for this staffing role?")
    if request.subject_scope == "workforce" and proposed.subjects and proposed.objective != "rank":
        return clarify("Do you mean the workforce as a group or a particular employee?")
    if (original and proposed.objective == "eligibility"
            and not requested_subjects and not original.pool_census):
        return clarify("Which evaluated group or eligibility condition should I count?")
    if request.comparison and proposed.objective in {"requirements", "capacity", "training", "rank"} and len(proposed.subjects) != 2:
        return clarify("Name both evaluated candidates for a comparison, or ask about one candidate separately.",
                       "historical_reference")
    if proposed.objective == "capacity" and not (CAPACITY_TARGET.search(request.question) or request.prior_capacity):
        return clarify("Which project staffing availability or capacity do you want to check?")
    if proposed.objective == "capacity" and not proposed.subjects and INDIVIDUAL_CAPACITY.search(request.question):
        return clarify("Which candidate's available capacity should I check?", "candidate_requirements")
    if proposed.objective == "capacity" and not proposed.subjects and original and not original.workforce_capacity:
        return clarify("Do you want the evaluated workforce's capacity or an individual employee's capacity?")
    if proposed.objective == "rank" and "rank" not in request.compatible_objectives:
        return clarify("Are you asking who ranks highest for this staffing role?")
    if proposed.objective == "rank" and original and not original.rank_command:
        return clarify("Which evaluated group and ranking criteria should I use?")
    if original and original.prefer_rank and proposed.objective not in {"rank", "history"}:
        return clarify("Are you asking for the highest-ranked candidate for this staffing role?")
    if original and original.role_query and proposed.objective not in {"role", "history"}:
        return clarify("Are you asking for the saved requirements for this staffing role?")
    if proposed.objective == "training" and "training" not in request.compatible_objectives and not (
            request.bound_subject_ids or SUBJECT_CONTINUATION.fullmatch(request.question.strip())
            or PENDING_CHOICE.fullmatch(request.question.strip())
            or len(request.question.rstrip("?.! ").split()) <= 3):
        return clarify("Are you asking what the employee should improve, or which requirements they already meet?",
                       "candidate_requirements")
    if (request.history_selected and proposed.objective in {"comparison", "scenario"}
            and not (original.historical_view or PENDING_CHOICE.fullmatch(request.question.strip()))):
        return clarify("Do you want to review that earlier staffing result? Reply with what you would like to compare.",
                       "historical_reference")
    if proposed.objective in {"history", "claim"} and not proposed.source_message_id:
        return clarify("Which earlier staffing result should I use?", "historical_reference")
    if proposed.objective == "requirements" and request.history_selected and not (
            "requirements" in request.compatible_objectives
            or PENDING_CHOICE.fullmatch(request.question.strip())
            or HISTORICAL_SUBJECT.fullmatch(request.question.strip())
            or ((continuation := SUBJECT_CONTINUATION.fullmatch(request.question.strip()))
                and HISTORICAL_SUBJECT.fullmatch(continuation["subject"]))):
        return clarify("What staffing requirement about that earlier candidate should I check?", "historical_reference")
    if proposed.objective == "scenario" and proposed.allocation is None:
        return clarify("Which hypothetical staffing allocation do you want to evaluate?")
    if proposed.objective == "comparison" and not request.covered_comparison:
        return clarify("Which pair and supported comparison criterion should I use?", "historical_reference")
    if request.unresolved_threshold:
        return clarify("Which single capacity threshold should I check?")
    if request.threshold and (proposed.objective != "capacity" or len(proposed.subjects) != 1):
        return clarify("Which candidate's available staffing capacity should I check against that threshold?")
    if original:
        objectives = original.objectives
        if "scenario" in objectives and original.numeric and original.numeric.exact is not None and original.capacity_metric:
            compatible = {"capacity"}
        elif "scenario" in objectives and original.numeric and original.numeric.exact is not None:
            compatible = {"scenario", "requirements"} if requested_subjects else {"scenario"}
        elif "training" in objectives:
            compatible = {"training"}
        elif (original.historical_scenario and proposed.objective == "scenario"
                and objectives.intersection({"requirements", "capacity", "training", "blockers", "comparison"})):
            compatible = objectives - {"scenario"}
        elif proposed.objective == "claim" and claim_followup(request.question):
            compatible = {"claim"}
        elif "capacity" in objectives:
            compatible = {"capacity", "comparison"} if request.comparison else {"capacity"}
        elif "blockers" in objectives and not requested_subjects:
            compatible = {"blockers", "claim"}
        elif "comparison" in objectives and request.comparison and len(requested_subjects) > 1:
            compatible = {"comparison"}
        elif "requirements" in objectives and requested_subjects and not request.comparison:
            compatible = {"requirements", "eligibility"}
        else:
            compatible = None
        if compatible and proposed.objective not in compatible and proposed.objective not in {"failed_followup"}:
            return clarify("Which staffing operation should I use for that request?")
    if (proposed.subjects and proposed.objective in _CANDIDATE_COMMANDS
            and proposed.objective not in request.candidate_coverage.operations):
        return clarify("I couldn't verify the complete candidate request. Which saved staffing check should I use?",
                       "candidate_requirements")
    return ValidatedExecution(proposed, request)


def execute_validated(execution: ValidatedExecution):
    return execution.plan.render()


RENDERED_TOPICS = {
    "requirements": {"candidate_requirements", "eligibility"},
    "capacity": {"schedule", "schedule_pool"},
    "training": {"training_priorities"},
    "comparison": {"comparison"},
    "rank": {"closest"},
    "blockers": {"eligibility_blockers", "mandatory_skill_gaps", "sourcing", "eligibility_count", "other_blockers"},
    "eligibility": {"eligibility", "eligibility_count"},
    "scenario": {"scenario"},
    "role": {"role_requirements"},
    "claim": {"candidate_requirements", "schedule", "schedule_pool", "mandatory_skill_gaps",
              "eligibility_count", "other_blockers", "eligibility_blockers"},
    "history": {"candidate_requirements", "schedule", "schedule_pool", "training_priorities", "comparison",
                "mandatory_skill_gaps", "eligibility_count", "other_blockers", "eligibility_blockers"},
}


def rendered_scope_matches(execution, topic, subjects):
    approved = execution.plan
    requested = set(execution.request.subject_ids) | set(execution.request.bound_subject_ids)
    return (approved.subjects == subjects and
            (not requested or requested == set(subjects)) and
            (approved.objective not in RENDERED_TOPICS or topic in RENDERED_TOPICS[approved.objective]))


def measure_threshold(minimum, threshold):
    amount = threshold.values[0]
    minimum = Decimal(str(minimum))
    operator = threshold.operator
    if threshold.negated:
        operator = COMPLEMENT[operator]
    if operator == "gt":
        return minimum > amount, f"above {amount:f}%"
    if operator == "ge":
        return minimum >= amount, f"at least {amount:f}%"
    if operator == "lt":
        return minimum < amount, f"below {amount:f}%"
    if operator == "eq":
        return minimum == amount, f"exactly {amount:f}%"
    if operator == "ne":
        return minimum != amount, f"different from {amount:f}%"
    return minimum <= amount, f"at most {amount:f}%"
