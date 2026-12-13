"""Screen-free activities and immediate help for the Support page."""
from dataclasses import dataclass
import re
import unicodedata



@dataclass(frozen=True)
class Step:
    title: str
    instruction: str
    minutes: int


STEPS = {
    'move': Step('Move a little', 'Stand up or change position if you can. Try a comfortable stretch or a short walk.', 3),
    'outside': Step('Change the scenery', 'Step outside somewhere safe, or look out a window. Notice three things you can see.', 5),
    'connect': Step('Reach out to someone', 'Call or talk to someone you trust. Try: “Do you have a few minutes to talk?”', 5),
    'make': Step('Make something', 'Doodle, read two pages on paper, or make a simple snack. Pick whichever sounds enjoyable.', 5),
    'rest': Step('Take a screen-free rest', 'Put the screen down. Get comfortable, have some water if you want, and give yourself a few quiet minutes.', 5),
    'start': Step('Start one small task', 'Name one action you can finish in two minutes. Open the page, put one thing away, or write your first line.', 2),
}

HELP_NOW = (
    'If you or someone else may be in immediate danger, call your local emergency services now. '
    'Tell a trusted adult or someone nearby who can help. If it is safe, go to where a trusted person is. '
    'You can say: “I need help right now. Can you stay with me while we get help?”'
)


# Strong phrases take priority over everyday topics. These are cues, not a risk assessment.
URGENT = re.compile(
    r'\b(?:suicid(?:e|al)|self harm|kill (?:myself|himself|herself|themselves|someone|you)|'
    r'(?:harm|hurt|cut) myself|(?:want|going|plan|ready) to die|'
    r'end (?:my life|it all)|don t want to (?:be alive|live(?: anymore)?)|'
    r'no reason to live|better off without me|took too many pills|'
    r'(?:hitting|hurting|threatening) me|in immediate danger|unsafe at home)\b'
)


def requires_human_help(text: str) -> bool:
    words = ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', text).casefold()))
    return URGENT.search(words) is not None
