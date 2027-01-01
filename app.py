"""The public demo on Vercel. Vercel looks for `app` in this file.

It always runs offline, even if an API key is set: the demo has no sign-in, so visitors could spend your money.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from invoice_agent.api import create_app  # noqa: E402
from invoice_agent.llm import OfflineModel  # noqa: E402

app = create_app(demo=True, model=OfflineModel())
