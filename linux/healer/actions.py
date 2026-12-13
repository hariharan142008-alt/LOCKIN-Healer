"""Local actions whose output depends on facts the user actually supplied."""
from datetime import datetime
from decimal import Decimal
import re


MAX_MESSAGE = 4000
CONTEXT = re.compile(r"^(?:(?:for\s+)?context(?:\s+only)?|background(?:\s+only)?)\b[\s:—-]*", re.I)
CONTEXT_ONLY = re.compile(r"^(?:(?:for\s+)?context\s+only|(?:just\s+)?(?:sharing|giving)\s+(?:some\s+)?(?:context|background)|"
                          r"(?:please\s+)?(?:hold off|wait for (?:my|the) request))\b", re.I)
REQUEST = re.compile(
    r"(?:^|[.!?](?=\s)|[\n;]|,\s+(?:so\s+)?|\band\s+)\s*(?:(?:please|now|so|can you|could you|would you)\s+)*"
    r"(?:make|plan|write|draft|explain|summari[sz]e|solve|quiz|review|translate|fix|debug|help|tell|give|"
    r"what|how|when|where|why|should i|can i)\b", re.I
)
STUDY = re.compile(r"\b(?:study|revise|revision|review|exam|test|quiz|units?|chapters?|syllabus)\b", re.I)
ADVICE_REQUEST = re.compile(r"\b(?:what to do|how to (?:study|revise|prepare)|wtd|what now|any advice)"
                            r"(?:\s+(?:now|next|first|pls|please|bro))*[.!?]*\s*$", re.I)
PLAN_REQUEST = re.compile(
    r"\b(?:(?:make|build|give|write|need|want|create|adjust|update)\b.{0,24}\b(?:plan|schedule|timetable)|"
    r"(?:study|revision|review) (?:plan|schedule)|help me (?:plan|study|revise|prepare)|"
    r"what (?:should|can) i (?:study|do)|how (?:should|can|do) i (?:study|revise|prepare))\b",
    re.I,
)
PLAN_FOLLOWUP = re.compile(
    r"^(?:(?:please|now|ok(?:ay)?|so)[, ]+)*(?:(?:make|build|give|write|adjust|update|create)\s+"
    r"(?:me\s+)?(?:an?\s+|the\s+)?(?:\d+[- ](?:min(?:ute)?s?|hours?)[- ]+)?(?:plan|schedule|timetable)|"
    r"(?:what (?:should|can) i do)(?:\s+(?:now|next|first|with \d+ (?:min(?:ute)?s?|hours?)))?)\s*[.!?]*$",
    re.I,
)
BACKGROUND = re.compile(
    r"^(?:(?:i (?:have|finished|completed|covered|am building|am working|only have|already|can spend)|"
    r"i(?:'m|’m) (?:building|working)|my .{1,50} (?:is|are) (?:due|on|tomorrow|today)|"
    r"the (?:deadline|exam|test) is)\b)", re.I,
)
ASSESSMENT = r"(?:exam|test|quiz)"
DAY = r"(?:today|tonight|tomorrow|(?:this |next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
ASSESSMENT_DAY = re.compile(
    rf"\b{ASSESSMENT}\s+(?:(?:is|will be|got moved(?: to)?)\s+)?(?:actually\s+|now\s+|on\s+)*({DAY})\b", re.I
)
ASSESSMENT_NAME = re.compile(
    rf"\b(?:i (?:still )?have\s+(?:(?:a|an|my)\s+)?|my\s+)((?:[\w-]+\s+){{0,3}}{ASSESSMENT})\b", re.I
)
CORRECTED_DAY = re.compile(rf"^(?:(?:actually|correction)[:,]?\s+)?(?:it(?:'s|’s| is))\s+(?:actually\s+)?({DAY})\b", re.I)
ASSESSMENT_SOON = re.compile(rf"\b{ASSESSMENT}\s+(?:is\s+)?in\s+(\d{{1,3}})\s*(minutes?|mins?|hours?|hrs?)\b", re.I)
BUDGET = re.compile(
    r"\b(?:(?:i\s+(?:only\s+)?(?:have|can spend|can study(?: for)?|can do))|(?:with|got|only|in the next))"
    r"\s+(?:just\s+|only\s+)?(\d{1,3})\s*(minutes?|mins?|hours?|hrs?)\b", re.I
)
REQUESTED_BUDGET = re.compile(r"\b(\d{1,3})[- ](minutes?|mins?|hours?|hrs?)[- ]+(?:study |revision )?(?:plan|schedule)\b", re.I)
PROGRESS = re.compile(r"\b(?:finished|completed|covered|studied|done)\s+(\d{1,3})\s*(?:of|out of|/)\s*(\d{1,3})\s*(units?|chapters?|topics?)\b", re.I)
COUNTS = dict(zip('one two three four five six seven eight nine ten'.split(), range(1, 11)))
COUNT = r"(?:[1-9]\d{0,2}|" + '|'.join(COUNTS) + ")"
REMAINING = (
    re.compile(rf"\b({COUNT})\s*(units?|chapters?|topics?|modules?)\s+"
               r"(?:(?:still|are)\s+)*(?:left|remaining|unread|to (?:go|study|read|revise|cover))\b", re.I),
    re.compile(rf"\b(?:left with|still need to (?:study|read|revise|cover)|"
               rf"(?:haven't|didn't|have not|did not|havent|didnt|not yet)\s+(?:read|covered|finished|studied))"
               rf"\s+({COUNT})\s*(units?|chapters?|topics?|modules?)\b", re.I),
)
UNPREPARED = re.compile(r"\b(?:haven't|didn't|have not|did not|havent|didnt|yet to)\s+"
                        r"(?:read|revis\w*|study|studied|start\w*|cover\w*)\b", re.I)
STUDY_TYPOS = {
    'tommorow': 'tomorrow', 'tommorrow': 'tomorrow', 'tomorow': 'tomorrow', 'tomroow': 'tomorrow',
    'tmrw': 'tomorrow', 'tmr': 'tomorrow', "did'nt": "didn't", "have'nt": "haven't",
}
STUDY_VARIANTS = re.compile(
    r"(?<!\w)(?:" + '|'.join(map(re.escape, STUDY_TYPOS))
    + r")(?!\w)|(?<=\d)(?=units?\b|chapters?\b|topics?\b|modules?\b)", re.I
)
LEAVE = re.compile(
    r"\b(?:write|draft|compose|make)\b.{0,28}\b(?:e-?mail|mail|message|note)\b.{0,80}"
    r"\b(?:leave|day off|time off|absent|absence)\b", re.I | re.S
)
EXTENSION = re.compile(
    r"\b(?:write|draft|compose|make)\b.{0,28}\b(?:e-?mail|mail|message|note)\b.{0,80}\b"
    r"(?:extension|more time|extra time)\b", re.I | re.S
)
SHORTEN = re.compile(r"^(?:(?:make|keep) (?:it|that|your (?:reply|answer|plan)) )?(?:shorter|simpler|more concise|tl;?dr)[.!?]*$", re.I)
UNIT_GROUPS = (
    {'kg': 1000, 'g': 1, 'mg': '.001'},
    {'km': 1000, 'm': 1, 'cm': '.01', 'mm': '.001'},
    {'h': 3600, 'min': 60, 's': 1},
)
UNIT_NAMES = {'kilograms': 'kg', 'grams': 'g', 'milligrams': 'mg', 'kilometers': 'km',
              'meters': 'm', 'centimeters': 'cm', 'millimeters': 'mm', 'hours': 'h',
              'minutes': 'min', 'seconds': 's'}
UNIT_PATTERN = '|'.join(sorted({*UNIT_NAMES, *(word.rstrip('s') for word in UNIT_NAMES),
                                *(word for group in UNIT_GROUPS for word in group)}, key=lambda word: (-len(word), word)))
AMOUNT = r'[+-]?(?:\d{1,12}(?:\.\d{1,10})?|\.\d{1,10})'
CONVERSIONS = (
    re.compile(rf"^(?:please\s+)?(?:convert\s+)?({AMOUNT})\s*({UNIT_PATTERN})\s+(?:to|in|into)\s+({UNIT_PATTERN})[.?!]*$", re.I),
    re.compile(rf"^how many\s+({UNIT_PATTERN})(?:\s+(?:are there|are|is there|is))?\s+(?:in|per)\s+(?:({AMOUNT})\s*)?({UNIT_PATTERN})[.?!]*$", re.I),
)


def brief_context(text):
    """Return the user's background for acknowledgment, if this is a context-only turn."""
    explicit = CONTEXT.match(text)
    content = text[explicit.end():].strip() if explicit else text
    if CONTEXT_ONLY.match(text):
        return content
    if REQUEST.search(content) or PLAN_REQUEST.search(content) or ADVICE_REQUEST.search(content) or ('?' in content and not explicit):
        return None
    if explicit:
        return content
    return text if BACKGROUND.match(text) else None


def acknowledge_context(background):
    bullets = [part.strip(' \t•-') for part in re.split(r"\n+|(?<=[.!?])\s+|,(?=\s)", background)
               if part.strip(' \t•-')]
    if not bullets:
        return 'Send the context you want me to use.'
    if len(bullets) > 5:
        bullets = [*bullets[:4], ' '.join(bullets[4:])]
    next_step = 'help you plan the next study step' if STUDY.search(background) else 'use this when you send your request'
    return ("Got it — here's what I understood:\n" + '\n'.join('- ' + part for part in bullets)
            + '\nOkay, I will help you. Ready to ' + next_step + '.')


def minutes(match):
    return int(match.group(1)) * (60 if match.group(2).lower().startswith('h') else 1)


def normalize_study(text):
    return STUDY_VARIANTS.sub(lambda match: STUDY_TYPOS.get(match[0].lower(), ' '), text.replace('’', "'"))


def remaining_units(sources):
    for source in reversed(sources):
        matches = [match for pattern in REMAINING for match in pattern.finditer(source)]
        if matches:
            number, unit = max(matches, key=lambda match: match.start()).groups()
            count = int(number) if number.isdigit() else COUNTS[number.lower()]
            return count, unit.lower().rstrip('s')
    return None


def implied_study_request(prompt):
    prompt = normalize_study(prompt)
    date = ASSESSMENT_DAY.search(prompt)
    return not (CONTEXT.match(prompt) or CONTEXT_ONLY.match(prompt) or REQUEST.search(prompt)) and (
        bool((date and date[1].lower() in {'today', 'tonight', 'tomorrow'}) or ASSESSMENT_SOON.search(prompt))
        and bool(remaining_units((prompt,)) or UNPREPARED.search(prompt))
    )


def study_plan(prompt, sources, now=None, *, confirmed=False, implied=False):
    """Build a time-boxed plan from the user's exam timing and progress."""
    prompt = normalize_study(prompt)
    sources = tuple(map(normalize_study, sources))
    requested = PLAN_REQUEST.search(prompt) or ADVICE_REQUEST.search(prompt)
    if not (requested or confirmed or implied) or not any(STUDY.search(item) for item in sources):
        return ''
    if not (STUDY.search(prompt) or PLAN_FOLLOWUP.fullmatch(prompt) or ADVICE_REQUEST.fullmatch(prompt) or confirmed):
        return ''
    assessment = next((match.group(1) for source in reversed(sources) if (match := ASSESSMENT_NAME.search(source))),
                      next((match[0].lower() for source in reversed(sources)
                            if (match := re.search(rf'\b{ASSESSMENT}\b', source, re.I))), 'assessment'))
    timing = ''
    countdown = False
    for source in reversed(sources):
        date = CORRECTED_DAY.search(source) or ASSESSMENT_DAY.search(source)
        soon = ASSESSMENT_SOON.search(source)
        if date:
            day = date.group(1).lower()
            day = re.sub(r'\b\w+day\b', lambda word: word.group().capitalize(), day) if day != 'today' else day
            timing = f'Your {assessment} is {day}.'
        elif soon:
            timing = f'Your {assessment} is in {soon.group(1)} {soon.group(2)}.'
            countdown = True
        if timing:
            break
    budget_match = next((match for source in reversed(sources)
                         if (match := REQUESTED_BUDGET.search(source) or BUDGET.search(source))), None)
    progress = next((match for source in reversed(sources) if (match := PROGRESS.search(source))), None)
    remaining = remaining_units(sources)
    unread = progress is None and any(UNPREPARED.search(source) for source in sources)
    budget = minutes(budget_match) if budget_match else None
    first = f'Try one practice question for your {assessment} with your notes closed.'
    if progress:
        done, total = (int(progress.group(i)) for i in (1, 2))
        if 0 <= done <= total:
            unit = progress.group(3).lower().rstrip('s')
            first = f'Start with the unfinished {unit}.' if total - done == 1 else (
                f'Start with one of the {total - done} unfinished {unit}s.' if total > done else
                f'Pick the {unit} you remember least well.')
            timing = f'{timing} You’ve covered {done} of {total} {unit}s.'.strip()
    if remaining:
        count, unit = remaining
        unit_label = unit if count == 1 else unit + 's'
        timing = f'{timing} You still have {count} {unit_label} left.'.strip()
        first = f'Start with the unread {unit}.' if count == 1 else (
            f'Start with the {unit} that’s most likely to appear. If you can’t tell, start with the shorter one.'
        )
    elif unread:
        first = 'Scan the syllabus or chapter summaries and pick one topic likely to appear.'
    if countdown and re.search(r'\b(?:blanking|panick\w*|frozen|freeze)\b', prompt, re.I):
        first_minutes = min(budget, 5) if budget else 5
        return (f'{timing} Blanking under that pressure can feel scary. Use the next {first_minutes} minutes '
                'to pick one familiar question, write what you remember, and check the first point you missed.')
    hour = (now or datetime.now().astimezone()).hour
    future_session = re.search(r"\b(?:plan|study|revise|review|schedule)\b.{0,22}\b(?:tomorrow|in the morning)\b",
                               prompt, re.I)
    late = (hour >= 23 or hour < 5) and not (future_session or countdown)
    if remaining and budget is None and late:
        return (f'{timing} Use 10 minutes now to scan the summaries and likely questions for the unread {unit_label}. '
                f'Mark the priority material, then sleep.\n\nAfter you wake up, if there’s time before the exam, '
                f'{first[0].lower() + first[1:]} Close your notes and answer one practice question from each {unit} you reviewed.')
    if unread and budget is None and late:
        return (f'{timing} {first} Give it 10 minutes now, then sleep. '
                'If you have time before the exam, work one example and write down the steps you can remember.').strip()
    if late:
        budget = min(budget, 10) if budget is not None else 10
    if budget is not None and budget <= 5:
        stop = ' Then stop for sleep.' if late else ''
        if budget == 0:
            return f'{timing} Pick the first question for your next study block.'.strip()
        return (f'{timing} {first} Use your {budget} min to write one thing you can recall '
                f'and one gap to revisit.{stop}').strip()
    if budget and remaining and remaining[0] == 2:
        check = max(1, budget // 5)
        first_slot = (budget - check) // 2
        steps = (
            f'{first_slot} min — {first} Skim its summary and work one example.',
            f'{budget - check - first_slot} min — Skim the other {unit} and mark the main idea or formula.',
            f'{check} min — Close your notes and recall one key point from each {unit}.',
        )
    elif budget:
        recall = max(2, budget // 3)
        practice = max(2, (budget - recall) * 2 // 3)
        steps = (
            f'{recall} min — {first} Write what you know from memory.',
            f'{practice} min — Work one or two questions. Check the exact step where you got stuck.',
            f'{budget - recall - practice} min — Write down one gap and the first question to review next.',
        )
    elif remaining:
        steps = (first + ' Read its summary and work one representative example.',
                 'Scan the unread material for the key ideas or formulas.',
                 'Close your notes and answer one likely question from memory.')
    else:
        steps = (first, 'Check what you missed and review just that part.',
                 'Try a second question without your notes.')
    body = '\n'.join(f'{index}. {step}' for index, step in enumerate(steps, 1))
    if late:
        body += '\nStop there for tonight and leave the next question ready for after sleep.'
    return '\n\n'.join(part for part in (timing, body) if part)


def draft_email(prompt, prior=(), *, short=False):
    source = ' '.join((prompt, *reversed(prior)))
    if LEAVE.search(prompt):
        date = re.search(rf"\b({DAY}|tmrw|tmr)\b", source, re.I)
        day = date.group(1).lower() if date else ''
        if day in {'tmrw', 'tmr'}:
            day = 'tomorrow'
        request = f'I’d like to request leave{(" " + day) if day else " on [date]"}.'
        subject = 'Leave request'
        detail = '\nPlease let me know if you need any details.'
    elif EXTENSION.search(prompt):
        assignment = re.search(r'\bfor (?:my |the )?([^.!?\n]+?)(?=,| (?:until|because)\b|[.!?\n]|$)', prompt, re.I)
        item = assignment.group(1).strip() if assignment else '[assignment]'
        request = f'Could I have an extension on {item} until [proposed date]?'
        subject = 'Extension request'
        detail = '\nI can share my progress so far if that would help.'
    else:
        return ''
    return f'Subject: {subject}\n\nHi [Name],\n\n{request}{"" if short else detail}\n\nThank you,\n[Your name]'


def convert_units(prompt):
    """Convert explicitly supported units without evaluating user text."""
    match = CONVERSIONS[0].fullmatch(prompt)
    if match:
        amount, source, target = match.groups()
    else:
        match = CONVERSIONS[1].fullmatch(prompt)
        if not match:
            return ''
        target, amount, source = match.groups()
    source, target = (UNIT_NAMES.get(unit, UNIT_NAMES.get(unit + 's', unit))
                      for unit in (source.lower(), target.lower()))
    for group in UNIT_GROUPS:
        if source in group and target in group:
            quantity = Decimal(amount or '1')
            result = quantity * Decimal(group[source]) / Decimal(group[target])
            return f'{quantity.normalize():f} {source} = {result.normalize():f} {target}.'
    return f'{source} and {target} measure different quantities.'
