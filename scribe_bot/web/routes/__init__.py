"""Pages and actions, one module per area (P4, 2026-11-26: routes.py was 3,800 lines). The areas register on
one router in their original order (FastAPI matches routes in that order). Every name stays importable from
scribe_bot.web.routes, as before."""
from scribe_bot.web.routes import _shared
from scribe_bot.web.routes import today
from scribe_bot.web.routes import talks
from scribe_bot.web.routes import undo_bar
from scribe_bot.web.routes import tasks
from scribe_bot.web.routes import people
from scribe_bot.web.routes import review
from scribe_bot.web.routes import search
from scribe_bot.web.routes import capture
from scribe_bot.web.routes import settings
from scribe_bot.web.routes import offline

for _m in (_shared, today, talks, undo_bar, tasks, people, review, search, capture, settings, offline):
    globals().update({k: v for k, v in vars(_m).items() if not k.startswith('__')})
