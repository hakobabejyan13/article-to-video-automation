"""Article-to-video pipeline: one article file in, one MP4 explainer out.

Nothing in this package may be specific to one article, URL or publisher.
"""

__version__ = "0.1.0"

import warnings as _warnings

# urllib3 (pulled in by trafilatura) warns on import that optional SOCKS support is
# not installed; the pipeline never uses a SOCKS proxy.
_warnings.filterwarnings("ignore", message="SOCKS support in urllib3")
