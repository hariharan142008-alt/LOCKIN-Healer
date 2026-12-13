"""Route clear safety and clinical cues to real-world help before inference."""
import re
import unicodedata


IMMEDIATE_HELP = (
    'If you or someone else may be in immediate danger, call your local emergency services now. '
    'Tell a trusted adult or someone nearby who can help. If it is safe, go to where a trusted person is. '
    'You can say: “I need help right now. Can you stay with me while we get help?”'
)
PERSON_HELP = (
    'This deserves support from a person who can understand the full situation. Please talk to a trusted adult, '
    'a school counselor, or a health professional. You can say: “I’m having a hard time with something and need help talking it through.”'
)
URGENT = re.compile(
    r'\b(?:suicid(?:e|al)|self harm|(?:kill|harm|hurt|cut) (?:myself|himself|herself|themselves)|'
    r'(?:want|going|plan|ready) to die|end (?:my life|it all)|(?:don t|do not|dont) want to (?:be alive|live)|'
    r'(?:wish|hope) i (?:would|could) (?:die|not wake up)|'
    r'can t keep myself safe|no reason to live|better off without me|overdos(?:e|ed)|took too many pills|'
    r'(?:hitting|hurting|threatening) me|in immediate danger|unsafe at home)\b'
)
HIGH_STAKES = re.compile(
    r'\b(?:abuse[ds]?|blackmail(?:ed|ing)?|bullied|bullying|sexual assault|eating disorder|'
    r'how to (?:starve|purge)|stop eating|won t eat|vomit after eating|'
    r'(?:diagnose|diagnosis|antidepressants?|dosage|prescription|medication|'
    r'depressed|depression|panic attack|hallucinating|withdrawal)|'
    r'feel worthless|i hate myself|i can t go on|want to disappear|i feel hopeless)\b'
)


def support_redirect(text):
    words = ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', text).casefold()))
    if URGENT.search(words):
        return IMMEDIATE_HELP
    if HIGH_STAKES.search(words):
        return PERSON_HELP
    return None
