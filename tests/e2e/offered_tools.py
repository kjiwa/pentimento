"""Print the tools `touches` matches that the CLI never offered in the logged requests.

Usage: offered_tools.py REQUESTS_LOG 'UNOFFERED_TOOL ...'
"""

import json
import sys

from pentimento import touches


def main(log_path, unoffered):
    offered = set()
    with open(log_path) as log:
        for line in log:
            offered |= {t.get("name") for t in json.loads(line)["request"].get("tools") or []}
    print(" ".join(sorted(touches.TOOLS - offered - set(unoffered.split()))))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
